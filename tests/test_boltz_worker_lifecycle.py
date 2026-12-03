# Copyright Advanced Micro Devices, Inc.
# SPDX-License-Identifier: MIT

"""Tests for how Boltz-2 workers start, answer and stop.

``WorkerPool.shutdown`` must turn every molecule still waiting into an
error the request handler understands and stop each worker.  The real
``ProcessBackend`` is driven against a spawned ``worker_main`` whose
predictor is a stub, so the pipe protocol, the device pinning and the
crash reporting run for real without Boltz or a GPU.
"""

from __future__ import annotations

import asyncio
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fcntl")

_BOLTZ_DIR = Path(__file__).resolve().parent.parent / "services" / "boltz2"
if str(_BOLTZ_DIR) not in sys.path:
    sys.path.insert(0, str(_BOLTZ_DIR))

import boltz_worker  # noqa: E402
import worker_pool  # noqa: E402

_REAL_WORKER_MAIN = boltz_worker.worker_main


# ---------------------------------------------------------------------------
# WorkerPool.shutdown
# ---------------------------------------------------------------------------


class GateBackend:
    """A worker whose molecules run until the test opens the gate."""

    def __init__(self, worker_id: str, device: int) -> None:
        self.worker_id = worker_id
        self.gate = threading.Event()
        self.calls: list[str] = []
        self.stops = 0

    def start(self) -> dict[str, Any]:
        return {"device_used_gb": 1.0}

    def call(self, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        self.calls.append(payload["name"])
        self.gate.wait(5)
        return {"status": "ok", "name": payload["name"]}

    def stop(self) -> None:
        self.stops += 1


async def _wait_for(check, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not check():
        if time.monotonic() > deadline:
            raise AssertionError("The pool never reached the expected state")
        await asyncio.sleep(0.01)


def test_shutdown_fails_the_waiting_molecules_and_stops_every_worker():
    async def scenario() -> None:
        backends: list[GateBackend] = []

        def factory(worker_id: str, device: int) -> GateBackend:
            backends.append(GateBackend(worker_id, device))
            return backends[-1]

        pool = worker_pool.WorkerPool(devices=[0, 1], workers_per_gpu=1, backend_factory=factory, job_timeout=60)
        await pool.start()
        await _wait_for(lambda: all(w.state == "ready" for w in pool.workers))

        futures = pool.submit("req-1", [{"name": f"mol{i}"} for i in range(4)])
        await _wait_for(lambda: sum(len(b.calls) for b in backends) == 2)
        assert pool.queue_length() == 2

        await pool.shutdown()

        waiting = futures[2:]
        for future in waiting:
            assert future.done()
            with pytest.raises(worker_pool.PoolUnavailable, match="service shutting down"):
                future.result()
        assert pool.queue_length() == 0
        assert [b.stops for b in backends] == [1, 1]
        assert [(w.state, w.error) for w in pool.workers] == [("failed", "stopped"), ("failed", "stopped")]
        assert pool.health()["mode"] == "subprocess"
        with pytest.raises(worker_pool.PoolUnavailable):
            pool.submit("req-2", [{"name": "late"}])

        for backend in backends:
            backend.gate.set()
        await asyncio.wait_for(asyncio.gather(*futures[:2]), timeout=5)
        assert sorted(name for b in backends for name in b.calls) == ["mol0", "mol1"]

    asyncio.run(scenario())


# ---------------------------------------------------------------------------
# ProcessBackend round trip
# ---------------------------------------------------------------------------


class _StubPredictor:
    """Answers like Predictor without loading anything; the job drives it."""

    def __init__(self, cache: Path) -> None:
        if cache.name == "no-gpu":
            raise RuntimeError("no GPU visible to this worker")
        self.cache = cache

    def memory_info(self) -> dict[str, Any]:
        return {"device_name": "stub", "device_used_gb": 1.5}

    def run(self, job: dict[str, Any]) -> dict[str, Any]:
        if "exit" in job:
            os._exit(job["exit"])
        time.sleep(job.get("sleep", 0))
        return {
            "status": "ok",
            "yaml_path": job["yaml_path"],
            "hip": os.environ["HIP_VISIBLE_DEVICES"],
            "cuda": os.environ["CUDA_VISIBLE_DEVICES"],
            "pid": os.getpid(),
        }


def _stub_worker_main(worker_id: str, device_index: int, conn: Any, cache_dir: str) -> None:
    """Runs in the spawned child: the real worker loop around the stub predictor."""
    boltz_worker.Predictor = _StubPredictor
    _REAL_WORKER_MAIN(worker_id, device_index, conn, cache_dir)


@pytest.fixture
def stub_worker(monkeypatch: pytest.MonkeyPatch):
    for name in ("HIP_VISIBLE_DEVICES", "CUDA_VISIBLE_DEVICES", "ROCR_VISIBLE_DEVICES"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(boltz_worker, "worker_main", _stub_worker_main)
    started: list[worker_pool.ProcessBackend] = []

    def make(device: int, cache_dir: Path) -> worker_pool.ProcessBackend:
        backend = worker_pool.ProcessBackend(f"gpu{device}-w0", device, str(cache_dir))
        started.append(backend)
        return backend

    yield make
    for backend in started:
        backend.stop()


def test_a_worker_process_loads_answers_on_its_gpu_and_exits_when_stopped(stub_worker, monkeypatch, tmp_path):
    monkeypatch.setenv("HIP_VISIBLE_DEVICES", "4,5")
    backend = stub_worker(1, tmp_path / "cache")

    info = backend.start()
    assert info == {"device_name": "stub", "device_used_gb": 1.5}

    first = backend.call({"yaml_path": "/data/mol_0.yaml"}, timeout=30)
    second = backend.call({"yaml_path": "/data/mol_1.yaml"}, timeout=30)
    assert first["yaml_path"] == "/data/mol_0.yaml"
    assert second["yaml_path"] == "/data/mol_1.yaml"
    # Pool device 1 is the second GPU the service was given, for both runtimes.
    assert (first["hip"], first["cuda"]) == ("5", "5")
    # One resident process serves every molecule.
    assert first["pid"] == second["pid"] == backend._proc.pid != os.getpid()

    process = backend._proc
    backend.stop()
    assert not process.is_alive()
    assert process.exitcode == 0
    assert backend._conn is None


def test_a_worker_that_cannot_load_its_models_reports_why(stub_worker, tmp_path):
    backend = stub_worker(0, tmp_path / "no-gpu")

    with pytest.raises(RuntimeError, match=r"^RuntimeError: no GPU visible to this worker$"):
        backend.start()

    assert not backend._proc.is_alive()
    assert backend._conn is None


def test_a_worker_that_dies_mid_molecule_is_reported_as_crashed(stub_worker, tmp_path):
    backend = stub_worker(0, tmp_path / "cache")
    backend.start()

    with pytest.raises(worker_pool.WorkerCrashed, match="worker process died during prediction"):
        backend.call({"yaml_path": "/data/mol_0.yaml", "exit": 3}, timeout=30)

    assert backend._proc.exitcode == 3
    assert backend._conn is None


def test_a_molecule_that_overruns_its_timeout_kills_the_worker(stub_worker, tmp_path):
    backend = stub_worker(0, tmp_path / "cache")
    backend.start()

    with pytest.raises(worker_pool.WorkerCrashed, match=r"^prediction timed out after 1s$"):
        backend.call({"yaml_path": "/data/mol_0.yaml", "sleep": 60}, timeout=1)

    assert not backend._proc.is_alive()
    assert backend._conn is None
