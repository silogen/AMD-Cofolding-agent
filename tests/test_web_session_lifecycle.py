# Copyright Advanced Micro Devices, Inc.
# SPDX-License-Identifier: MIT

"""Tests for how the gateway keeps, forgets, reloads and deletes sessions.

Only so many sessions stay in memory; the oldest idle ones are dropped, but
never one working on its own or one a browser is watching.  A dropped
session comes back from disk on its next use, and one whose turn was cut
short by a restart says so.  These drive ``SessionManager`` with fake agents,
so they need neither FastAPI nor an LLM.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

import pytest

from reinvent4_agent.web import sessions as web_sessions
from reinvent4_agent.web.sessions import LiveSession, SessionManager, SessionStore

SESSION_ID = "s-20260101-000000-abcdef"


class FakeBackend:
    def __init__(self) -> None:
        self.reasoning_effort: str | None = None
        self.history: list[dict[str, Any]] = []

    def export_history(self) -> list[dict]:
        return list(self.history)

    def import_history(self, history: list[dict]) -> None:
        self.history = list(history)


class FakeAgent:
    """Answers once *release* is set (at once by default) and keeps an LLM history."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.context_tokens = 0
        self.local_tools: dict[str, Any] = {}
        self.backend = FakeBackend()
        self.release = asyncio.Event()
        self.release.set()

    async def chat(self, content: str) -> str:
        self.asked.append(content)
        await self.release.wait()
        self.backend.history += [{"role": "user", "content": content}, {"role": "assistant", "content": "On it."}]
        self.total_input_tokens += 1200
        self.total_output_tokens += 80
        return "On it."

    def reset_history(self) -> None:
        self.backend.history = []


def make_store(tmp_path: Path) -> SessionStore:
    return SessionStore(tmp_path / "sessions")


def make_manager(tmp_path: Path) -> SessionManager:
    return SessionManager(make_store(tmp_path), lambda handler: FakeAgent())


@pytest.fixture(autouse=True)
def _no_real_wait(monkeypatch):
    monkeypatch.setattr(web_sessions, "AUTO_TURN_DELAY_S", 0.0)


async def wait_until(check: Any, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not check():
        if time.monotonic() > deadline:
            raise AssertionError("The session never reached the expected state")
        await asyncio.sleep(0.005)


async def settle(live: LiveSession) -> None:
    await wait_until(lambda: not live.busy and live.auto_task is None)
    await asyncio.sleep(0.02)


async def one_turn(live: LiveSession, content: str) -> None:
    assert live.start_turn(content)
    await settle(live)


# -- which sessions stay in memory -------------------------------------------


def test_eviction_keeps_autonomous_and_watched_sessions_and_reloads_the_dropped_one(tmp_path, monkeypatch):
    monkeypatch.setattr(web_sessions, "MAX_LIVE_SESSIONS", 2)

    async def run() -> None:
        manager = make_manager(tmp_path)
        autonomous = manager.create()
        autonomous.set_autonomy(60)
        watched = manager.create()
        watched.subscribe()
        old = manager.create()
        await one_turn(old, "Design BRD4 binders")
        # Over the limit, but neither of the others is idle and a new session is never dropped.
        assert set(manager._live) == {autonomous.id, watched.id, old.id}

        newer = manager.create()
        assert set(manager._live) == {autonomous.id, watched.id, newer.id}

        reloaded = manager.get(old.id)
        assert reloaded is not None and reloaded is not old
        assert [(e["seq"], e["type"]) for e in reloaded.events] == [(e["seq"], e["type"]) for e in old.events]
        assert reloaded.agent.backend.history == old.agent.backend.history != []
        assert (reloaded.agent.total_input_tokens, reloaded.agent.total_output_tokens) == (1200, 80)
        assert reloaded.meta["title"] == "Design BRD4 binders"
        # Loading it made room again, at the idle newcomer's expense.
        assert set(manager._live) == {autonomous.id, watched.id, old.id}
        assert manager.get(old.id) is reloaded

        autonomous.set_autonomy(0)

    asyncio.run(run())


# -- a turn cut short by a restart ---------------------------------------------


def _write_session(store: SessionStore, events: list[dict[str, Any]]) -> None:
    store.create({"id": SESSION_ID, "title": "BRD4", "created": "", "updated": "", "turns": 1})
    for seq, event in enumerate(events, start=1):
        store.append_event(SESSION_ID, {**event, "seq": seq, "ts": ""})


def test_reloading_a_session_whose_turn_never_finished_reports_it_once(tmp_path):
    store = make_store(tmp_path)
    _write_session(
        store,
        [
            {"type": "user_message", "content": "Score these 40 molecules"},
            {"type": "status", "state": "busy"},
            {"type": "tool_call", "name": "score_molecules"},
        ],
    )

    async def run() -> None:
        live = SessionManager(store, lambda handler: FakeAgent()).get(SESSION_ID)
        assert live is not None
        assert not live.busy
        assert [(e["seq"], e["type"], e.get("state"), e.get("message")) for e in live.events[3:]] == [
            (4, "error", None, "The gateway restarted while this turn was running."),
            (5, "status", "idle", None),
        ]

        # Written down, so the next restart neither repeats nor loses it.
        again = SessionManager(store, lambda handler: FakeAgent()).get(SESSION_ID)
        assert again is not None
        assert [e["seq"] for e in again.events] == [1, 2, 3, 4, 5]

    asyncio.run(run())


def test_reloading_a_session_that_ended_idle_adds_nothing(tmp_path):
    store = make_store(tmp_path)
    _write_session(
        store,
        [
            {"type": "user_message", "content": "Hi"},
            {"type": "status", "state": "busy"},
            {"type": "assistant_message", "content": "Hello"},
            {"type": "status", "state": "idle"},
        ],
    )

    async def run() -> None:
        live = SessionManager(store, lambda handler: FakeAgent()).get(SESSION_ID)
        assert live is not None
        assert [e["seq"] for e in live.events] == [1, 2, 3, 4]

    asyncio.run(run())


# -- deleting ----------------------------------------------------------------


def test_deleting_a_session_forgets_it_in_memory_and_on_disk_and_drops_its_next_turn(tmp_path):
    async def run() -> None:
        manager = make_manager(tmp_path)
        live = manager.create()
        await one_turn(live, "Design BRD4 binders")
        assert [s["id"] for s in manager.list()] == [live.id]
        # Handed over between two turns: a continuation is queued at once.
        live.set_autonomy(60)
        assert live.auto_task is not None

        assert manager.delete(live.id) is True
        await asyncio.sleep(0.1)

        assert live.agent.asked == ["Design BRD4 binders"]
        assert live.id not in manager._live
        assert not manager.store.exists(live.id)
        assert not (manager.store.root / live.id).exists()
        assert manager.get(live.id) is None
        assert manager.list() == []

    asyncio.run(run())


def test_a_session_with_a_turn_running_is_not_deleted(tmp_path):
    async def run() -> None:
        manager = make_manager(tmp_path)
        live = manager.create()
        live.agent.release.clear()
        assert live.start_turn("Design BRD4 binders")
        await wait_until(lambda: live.agent.asked)

        assert manager.delete(live.id) is False
        assert manager.get(live.id) is live
        assert manager.store.exists(live.id)

        live.agent.release.set()
        await settle(live)
        assert manager.delete(live.id) is True
        assert not manager.store.exists(live.id)

    asyncio.run(run())
