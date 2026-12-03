# Copyright Advanced Micro Devices, Inc.
# SPDX-License-Identifier: MIT

"""Tests for state that more than one thread now reaches at once.

MCP tools run on worker threads, so the job manager singleton, the TTP store
and the structure attribution of ``score_molecules`` are all entered
concurrently.  Each test here drives the real code from several threads, or
with a write that fails part way, rather than asserting on the locks.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from unittest.mock import patch

import pytest

from reinvent4_mcp import config as config_module
from reinvent4_mcp.config import ProcessConfig, reset_config
from reinvent4_mcp.jobs import manager as manager_module
from reinvent4_mcp.jobs.manager import reset_job_manager
from reinvent4_mcp.tools.scoring import _structures_logged_since
from reinvent4_mcp.ttp.schema import TTP
from reinvent4_mcp.ttp.store import TTPStore

MINIMAL_TTP = {
    "id": "test-ttp",
    "name": "Test TTP",
    "scoring": {
        "objectives": [
            {"name": "SA Score", "type": "native", "component": "SAScore"},
        ],
    },
}

THREADS = 8


def _run_together(work, count: int = THREADS) -> list:
    """Run *work* on *count* threads released at the same moment."""
    start = threading.Barrier(count)
    results: list = [None] * count
    errors: list[BaseException] = []

    def run(index: int) -> None:
        try:
            start.wait(timeout=5)
            results[index] = work(index)
        except BaseException as exc:  # noqa: BLE001 - reported below
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(i,)) for i in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not any(thread.is_alive() for thread in threads), "a thread did not finish"
    assert not errors, f"threads raised: {errors}"
    return results


# ---------------------------------------------------------------------------
# The job manager singleton
# ---------------------------------------------------------------------------


class TestJobManagerSingleton:
    @pytest.fixture(autouse=True)
    def _clear(self, tmp_path: Path):
        # get_job_manager() builds a JobManager with no arguments, so the
        # config singleton is what decides where it writes.
        reset_config()
        reset_job_manager()
        config_module._process_config = ProcessConfig(
            jobs={"working_dir": str(tmp_path / "jobs"), "max_concurrent_jobs": 1},
            ttp={"storage_dir": str(tmp_path / "ttps")},
            logging={
                "level": "debug",
                "tb_logdir": str(tmp_path / "tb"),
                "log_dir": str(tmp_path / "logs"),
            },
        )
        yield
        reset_config()
        reset_job_manager()

    def test_concurrent_callers_share_one_manager(self):
        """Two first callers must not end up with a manager each."""
        built: list[object] = []
        real_init = manager_module.JobManager.__init__

        def slow_init(self, *args, **kwargs):
            # Widen the window the unguarded check used to leave open.
            threading.Event().wait(0.02)
            real_init(self, *args, **kwargs)
            built.append(self)

        with patch.object(manager_module.JobManager, "__init__", slow_init):
            with patch.object(manager_module.JobManager, "_promote_next_queued"):
                managers = _run_together(lambda _: manager_module.get_job_manager())

        assert len(built) == 1, f"built {len(built)} managers, expected 1"
        assert len({id(manager) for manager in managers}) == 1

    def test_the_queue_is_pushed_once(self):
        """Restoring and promoting a queued job must happen for one manager only."""
        with patch.object(manager_module.JobManager, "_promote_next_queued") as promote:
            _run_together(lambda _: manager_module.get_job_manager())
        assert promote.call_count == 1

    def test_a_manager_is_published_only_once_its_queue_is_picked_up(self):
        """No caller may receive a manager whose queue has not been promoted yet."""
        seen_during_promote: list[object] = []

        def promote(self):
            seen_during_promote.append(manager_module._manager)

        with patch.object(manager_module.JobManager, "_promote_next_queued", promote):
            manager_module.get_job_manager()

        assert seen_during_promote == [None]

    def test_a_failed_push_leaves_nothing_behind(self):
        """A manager that could not pick up its queue is not kept as the singleton."""
        with patch.object(
            manager_module.JobManager, "_promote_next_queued", side_effect=RuntimeError("no")
        ):
            with pytest.raises(RuntimeError):
                manager_module.get_job_manager()
        assert manager_module._manager is None

        with patch.object(manager_module.JobManager, "_promote_next_queued"):
            assert manager_module.get_job_manager() is not None


# ---------------------------------------------------------------------------
# The TTP store
# ---------------------------------------------------------------------------


@pytest.fixture
def store(tmp_path: Path) -> TTPStore:
    return TTPStore(tmp_path / "ttps")


class TestTTPStoreConcurrency:
    def test_no_update_is_lost(self, store: TTPStore):
        """Each of N updates must raise the version, so none overwrites another."""
        store.create(TTP.model_validate(MINIMAL_TTP))

        _run_together(lambda i: store.update("test-ttp", {"name": f"name-{i}"}))

        assert store.get("test-ttp").version == 1 + THREADS

    def test_every_version_it_counted_was_written(self, store: TTPStore):
        """A version the store handed out must have a snapshot on disk."""
        store.create(TTP.model_validate(MINIMAL_TTP))

        returned = _run_together(lambda i: store.update("test-ttp", {"name": f"name-{i}"}))

        versions = sorted(ttp.version for ttp in returned)
        assert versions == list(range(2, 2 + THREADS))
        for version in versions:
            assert store.get("test-ttp", version=version).version == version

    def test_only_one_creator_wins(self, tmp_path: Path):
        """Two threads creating the same id: one succeeds, the rest are refused."""
        fresh = TTPStore(tmp_path / "race")
        outcomes: list[str] = []
        lock = threading.Lock()

        def create(_: int) -> None:
            try:
                fresh.create(TTP.model_validate(MINIMAL_TTP))
                with lock:
                    outcomes.append("created")
            except FileExistsError:
                with lock:
                    outcomes.append("refused")

        _run_together(create)

        assert outcomes.count("created") == 1
        assert outcomes.count("refused") == THREADS - 1


class TestTTPStoreWrites:
    def test_a_reader_never_sees_a_half_written_file(self, store: TTPStore):
        """The current file is replaced whole, so it always parses."""
        store.create(TTP.model_validate(MINIMAL_TTP))
        path = store._current_path("test-ttp")
        stop = threading.Event()
        bad: list[str] = []

        def read_until_stopped() -> None:
            while not stop.is_set():
                try:
                    json.loads(path.read_text())
                except json.JSONDecodeError as exc:
                    bad.append(str(exc))
                except OSError:
                    pass

        reader = threading.Thread(target=read_until_stopped)
        reader.start()
        try:
            for i in range(60):
                store.update("test-ttp", {"name": f"name-{i}" * 200})
        finally:
            stop.set()
            reader.join(timeout=10)

        assert not bad, f"read a half-written file: {bad[:3]}"

    def test_a_failed_write_keeps_the_previous_version(self, store: TTPStore):
        """When replacing the current file fails, the old one is still readable."""
        store.create(TTP.model_validate(MINIMAL_TTP))
        current = store._current_path("test-ttp")
        before = current.read_text()

        with patch("reinvent4_mcp.ttp.store.os.replace", side_effect=OSError("disk full")):
            with pytest.raises(OSError):
                store.update("test-ttp", {"name": "never stored"})

        assert current.read_text() == before
        assert store.get("test-ttp").version == 1

    def test_a_failed_write_leaves_no_temporary_file(self, store: TTPStore):
        """A partial write must not litter the directory a listing walks."""
        store.create(TTP.model_validate(MINIMAL_TTP))

        with patch("reinvent4_mcp.ttp.store.os.replace", side_effect=OSError("disk full")):
            with pytest.raises(OSError):
                store.update("test-ttp", {"name": "never stored"})

        leftovers = [p.name for p in store._dir.iterdir() if p.name.endswith(".tmp")]
        assert leftovers == []
        assert [entry["id"] for entry in store.list_all()] == ["test-ttp"]

    def test_the_snapshot_is_written_before_the_current_file(self, store: TTPStore):
        """Stopping between the two must not leave a version with no snapshot."""
        store.create(TTP.model_validate(MINIMAL_TTP))
        written: list[str] = []
        real_replace = store._write.__globals__["os"].replace

        def record(src, dst):
            written.append(Path(dst).name)
            return real_replace(src, dst)

        with patch("reinvent4_mcp.ttp.store.os.replace", side_effect=record):
            store.update("test-ttp", {"name": "two"})

        assert written == ["test-ttp_v2.json", "test-ttp.json"]


# ---------------------------------------------------------------------------
# Structure attribution in score_molecules
# ---------------------------------------------------------------------------


def _record(smiles: list[str], structures: list[str]) -> str:
    return json.dumps(
        {
            "service": "boltz",
            "request": {"smiles": smiles, "params": {}},
            "response": {"artifacts": {"structures": structures}},
        }
    )


class TestStructureAttribution:
    @pytest.fixture
    def log(self, tmp_path: Path):
        path = tmp_path / "external_scoring.jsonl"
        path.touch()
        with patch("reinvent4_mcp.tools.scoring._EXTERNAL_SCORING_LOG", path):
            yield path

    def test_another_caller_s_structures_are_not_claimed(self, log: Path):
        """Two tool calls scoring at once must each get only their own poses."""
        log.write_text(
            _record(["CCO"], ["/shared/ours.cif"]) + "\n"
            + _record(["c1ccccc1"], ["/shared/theirs.cif"]) + "\n"
        )

        assert _structures_logged_since(0, ["CCO"]) == ["/shared/ours.cif"]
        assert _structures_logged_since(0, ["c1ccccc1"]) == ["/shared/theirs.cif"]

    def test_every_record_for_our_molecules_is_kept(self, log: Path):
        """One call can be split over several records; all of them count."""
        log.write_text(
            _record(["CCO", "CCC"], ["/shared/a.cif"]) + "\n"
            + _record(["CCC"], ["/shared/b.cif"]) + "\n"
            + _record(["c1ccccc1"], ["/shared/other.cif"]) + "\n"
        )

        assert _structures_logged_since(0, ["CCO", "CCC"]) == ["/shared/a.cif", "/shared/b.cif"]

    def test_records_before_the_offset_are_not_read(self, log: Path):
        """A pose from an earlier call is not reported as produced now."""
        earlier = _record(["CCO"], ["/shared/earlier.cif"]) + "\n"
        log.write_text(earlier + _record(["CCO"], ["/shared/now.cif"]) + "\n")

        assert _structures_logged_since(len(earlier), ["CCO"]) == ["/shared/now.cif"]

    def test_a_record_without_smiles_is_skipped(self, log: Path):
        """A malformed record must not be attributed to whoever asks first."""
        log.write_text(
            json.dumps({"response": {"artifacts": {"structures": ["/shared/stray.cif"]}}}) + "\n"
        )

        assert _structures_logged_since(0, ["CCO"]) == []

    def test_without_a_molecule_list_everything_is_read(self, log: Path):
        """The unfiltered form still works, for callers that know they are alone."""
        log.write_text(
            _record(["CCO"], ["/shared/a.cif"]) + "\n" + _record(["CCC"], ["/shared/b.cif"]) + "\n"
        )

        assert _structures_logged_since(0) == ["/shared/a.cif", "/shared/b.cif"]
