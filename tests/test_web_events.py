# Copyright Advanced Micro Devices, Inc.
# SPDX-License-Identifier: MIT

"""Smoke tests for the event handler behind the web UI.

The handler holds no socket: it only makes events and gives them to its sink,
so these tests collect the events in a list.  Run from the repository root::

    python -m pytest tests/test_web_events.py
"""

from __future__ import annotations

import json

from reinvent4_agent.web.events import MAX_RESULT_CHARS, WebSocketEventHandler


class Exotic:
    """A value that JSON cannot serialise."""

    def __repr__(self) -> str:
        return "<exotic>"


def test_a_tool_call_and_its_result_make_a_pair_with_the_same_id():
    events: list[dict] = []
    handler = WebSocketEventHandler(sink=events.append)

    handler.on_tool_call("list_runs", {"limit": 3})
    handler.on_tool_result("list_runs", "two runs", is_error=False)

    call, result = events
    assert call["type"] == "tool_call"
    assert call["name"] == "list_runs"
    assert call["arguments"] == {"limit": 3}
    assert result["type"] == "tool_result"
    assert result["name"] == "list_runs"
    assert result["result"] == "two runs"
    assert result["truncated"] is False
    assert result["isError"] is False
    assert result["id"] == call["id"]
    assert isinstance(result["elapsedMs"], int)


def test_the_handler_adds_its_own_label_but_keeps_a_label_the_event_has():
    events: list[dict] = []
    handler = WebSocketEventHandler(sink=events.append, agent_label="monitor")

    handler.on_notice("hello")
    handler._emit({"type": "notice", "message": "from elsewhere", "agent": "chat"})

    assert events[0]["agent"] == "monitor"
    assert events[1]["agent"] == "chat"


def test_an_exotic_value_becomes_text_so_the_event_stays_json():
    events: list[dict] = []
    handler = WebSocketEventHandler(sink=events.append)

    handler.on_tool_call("run", {"model": Exotic(), "steps": [Exotic()]})

    assert events[0]["arguments"] == {"model": "<exotic>", "steps": ["<exotic>"]}
    json.dumps(events[0])


def test_a_result_at_the_length_limit_stays_whole():
    events: list[dict] = []
    handler = WebSocketEventHandler(sink=events.append)

    handler.on_tool_result("run", "x" * MAX_RESULT_CHARS, is_error=False)

    assert events[0]["result"] == "x" * MAX_RESULT_CHARS
    assert events[0]["truncated"] is False


def test_a_result_one_character_over_the_limit_is_cut_and_marked():
    events: list[dict] = []
    handler = WebSocketEventHandler(sink=events.append)

    handler.on_tool_result("run", "x" * (MAX_RESULT_CHARS + 1), is_error=False)

    assert events[0]["result"] == "x" * MAX_RESULT_CHARS
    assert events[0]["truncated"] is True
