# Copyright Advanced Micro Devices, Inc.
# SPDX-License-Identifier: MIT

"""Tests for when a REINVENT job gives its concurrency slot back.

A slot is taken by every RUNNING job.  It must come free when the worker
process ends by itself, which the monitor thread notices without anyone
polling, and when the process could not be spawned at all; either way the
next queued job starts.  The worker process is a fake that runs until the
test lets it exit, so the real monitor thread does the noticing.
"""

from __future__ import annotations

import io
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable

import pytest

from reinvent4_mcp.config import ProcessConfig, reset_config
from reinvent4_mcp.jobs import manager as manager_module
from reinvent4_mcp.jobs.manager import JobManager, JobState, reset_job_manager

SCORER_CONFIG = {
    "type": "geometric_mean",
    "component": [{"QED": {"endpoint": [{"name": "QED", "weight": 1.0}]}}],
}


class FakeProcess:
    """A worker process that runs until ``exit`` is called."""

    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.returncode: int | None = None
        self.stderr = io.BytesIO(b"Traceback: CUDA error")
        self._ended = threading.Event()

    def exit(self, code: int) -> None:
        self.returncode = code
        self._ended.set()

    def wait(self, timeout: float | None = None) -> int:
        if not self._ended.wait(timeout):
            raise subprocess.TimeoutExpired("reinvent", timeout)
        assert self.returncode is not None
        return self.returncode

    def poll(self) -> int | None:
        return self.returncode


class FakePopen:
    """Stands in for ``subprocess.Popen``: hands out fake processes, or fails as told."""

    def __init__(self) -> None:
        self.processes: list[FakeProcess] = []
        self.failures: list[Exception] = []

    def __call__(self, *args: Any, **kwargs: Any) -> FakeProcess:
        if self.failures:
            raise self.failures.pop(0)
        process = FakeProcess(pid=4000 + len(self.processes))
        self.processes.append(process)
        return process

    def end_all(self) -> None:
        for process in self.processes:
            if process.returncode is None:
                process.exit(0)


@pytest.fixture(autouse=True)
def _clean_singletons():
    reset_config()
    reset_job_manager()
    yield
    reset_config()
    reset_job_manager()


@pytest.fixture
def popen(monkeypatch: pytest.MonkeyPatch):
    fake = FakePopen()
    monkeypatch.setattr(manager_module.subprocess, "Popen", fake)
    yield fake
    fake.end_all()


@pytest.fixture
def manager(tmp_path: Path) -> JobManager:
    config = ProcessConfig(
        jobs={"working_dir": str(tmp_path / "jobs"), "max_concurrent_jobs": 1},
        ttp={"storage_dir": str(tmp_path / "ttps")},
        logging={"level": "debug", "tb_logdir": str(tmp_path / "tb"), "log_dir": str(tmp_path / "logs")},
    )
    return JobManager(config)


def launch(manager: JobManager, name: str) -> dict[str, Any]:
    return manager.create_and_start(
        ttp_id=name,
        ttp_version=1,
        scorer_config=SCORER_CONFIG,
        model="/model/prior.model",
    )


def wait_until(check: Callable[[], bool], timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not check():
        if time.monotonic() > deadline:
            raise AssertionError("The jobs never reached the expected state")
        time.sleep(0.01)


def state(manager: JobManager, job_id: str) -> JobState:
    return manager._jobs[job_id].state


def started(manager: JobManager, job_id: str) -> bool:
    """Running with a process: the slot is claimed before the spawn, so RUNNING alone is too early."""
    job = manager._jobs[job_id]
    return job.state == JobState.RUNNING and job.started_at is not None


def test_a_process_that_ends_by_itself_frees_its_slot_for_the_next_job(manager, popen):
    first = launch(manager, "ttp-first")
    second = launch(manager, "ttp-second")
    assert first["state"] == "running"
    assert second["state"] == "queued"
    assert len(popen.processes) == 1

    # Nobody polls: the monitor thread sees the exit and hands the slot on.
    popen.processes[0].exit(0)
    wait_until(lambda: started(manager, second["job_id"]))

    done = manager._jobs[first["job_id"]]
    assert (done.state, done.exit_code, done.error) == (JobState.COMPLETED, 0, None)
    assert done.finished_at is not None
    assert manager._jobs[second["job_id"]].pid == popen.processes[1].pid


def test_a_process_that_fails_by_itself_frees_its_slot_too(manager, popen):
    first = launch(manager, "ttp-first")
    popen.processes[0].exit(1)
    wait_until(lambda: state(manager, first["job_id"]) == JobState.FAILED)

    failed = manager._jobs[first["job_id"]]
    assert failed.exit_code == 1
    assert failed.error == "Process exited with code 1. Last stderr: Traceback: CUDA error"

    again = launch(manager, "ttp-again")
    assert again["state"] == "running"
    assert "queue_position" not in again


def test_a_job_that_cannot_be_spawned_fails_and_gives_its_slot_back(manager, popen):
    popen.failures.append(OSError("[Errno 2] No such file or directory: 'python'"))

    broken = launch(manager, "ttp-broken")

    assert broken["state"] == "failed"
    assert "queue_position" not in broken
    job = manager._jobs[broken["job_id"]]
    assert job.error == "Failed to start process: [Errno 2] No such file or directory: 'python'"
    assert job.pid is None

    after = launch(manager, "ttp-after")
    assert after["state"] == "running"
    assert "queue_position" not in after


def test_a_queued_job_that_cannot_be_spawned_passes_the_slot_on(manager, popen):
    running = launch(manager, "ttp-running")
    unlucky = launch(manager, "ttp-unlucky")
    next_up = launch(manager, "ttp-next")
    assert (unlucky["queue_position"], next_up["queue_position"]) == (1, 2)

    popen.failures.append(OSError("Too many open files"))
    popen.processes[0].exit(0)
    wait_until(lambda: started(manager, next_up["job_id"]))

    assert state(manager, running["job_id"]) == JobState.COMPLETED
    assert state(manager, unlucky["job_id"]) == JobState.FAILED
    assert manager._jobs[unlucky["job_id"]].error == "Failed to start process: Too many open files"
    assert manager._jobs[next_up["job_id"]].pid == popen.processes[1].pid
    assert manager._running_count() == 1
