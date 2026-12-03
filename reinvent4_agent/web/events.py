# Copyright Advanced Micro Devices, Inc.
# SPDX-License-Identifier: MIT

"""Event handler that forwards agent events to a browser.

``reinvent4_agent.agent.AgentEventHandler`` is a synchronous protocol: the
agent calls the handler from inside its own event loop and expects the call to
return at once.  So the handler never awaits.  It makes a JSON-serialisable
event and gives it to the *sink* the session supplied, which sends it to the
listeners of that session.
"""

from __future__ import annotations

import itertools
import time
from collections.abc import Callable
from typing import Any

from reinvent4_agent.web.artifacts import extract_panels

#: Tool results can be very large (a full REINVENT results file).  The chat
#: keeps a readable excerpt; the panels carry the structured data.
MAX_RESULT_CHARS = 8000


class WebSocketEventHandler:
    """Implements ``AgentEventHandler`` by sending JSON-serialisable events.

    One handler belongs to one chat session.  Each event goes to *sink* in the
    order the agent produced it.
    """

    def __init__(
        self,
        sink: Callable[[dict[str, Any]], None],
        agent_label: str = "agent",
        id_prefix: str = "call",
    ) -> None:
        self.agent_label = agent_label
        self._sink = sink
        self._id_prefix = id_prefix
        self._ids = itertools.count(1)
        #: Id of the open call per tool name.  The agent runs a round's calls
        #: one after another, so at most one call per name is open.
        self._pending: dict[str, str] = {}
        self._started: dict[str, float] = {}
        self._arguments: dict[str, dict[str, Any]] = {}

    # -- AgentEventHandler ------------------------------------------------

    def on_thinking(self, text: str) -> None:
        self._emit({"type": "thinking", "content": text})

    def on_tool_call(self, name: str, arguments: dict[str, Any]) -> None:
        call_id = f"{self._id_prefix}-{next(self._ids)}"
        self._pending[name] = call_id
        self._started[call_id] = time.monotonic()
        self._arguments[call_id] = arguments
        self._emit(
            {
                "type": "tool_call",
                "id": call_id,
                "name": name,
                "arguments": _safe_json(arguments),
            }
        )

    def on_tool_result(self, name: str, result: str, is_error: bool) -> None:
        call_id = self._pending.pop(name, None)
        started = self._started.pop(call_id, None) if call_id else None
        arguments = self._arguments.pop(call_id, None) if call_id else None
        panels = [] if is_error else extract_panels(name, result, arguments)
        excerpt = result if len(result) <= MAX_RESULT_CHARS else result[:MAX_RESULT_CHARS]
        self._emit(
            {
                "type": "tool_result",
                "id": call_id,
                "name": name,
                "result": excerpt,
                "truncated": len(result) > MAX_RESULT_CHARS,
                "isError": is_error,
                "panels": panels,
                "elapsedMs": round((time.monotonic() - started) * 1000) if started is not None else None,
            }
        )

    def on_error(self, message: str) -> None:
        self._emit({"type": "error", "message": message})

    def on_notice(self, message: str) -> None:
        self._emit({"type": "notice", "message": message})

    def on_monitor_alert(self, alert: dict[str, Any]) -> None:
        self._emit({"type": "monitor_alert", "alert": _safe_json(alert)})

    def on_monitor_response(self, text: str) -> None:
        self._emit({"type": "monitor_response", "content": text})

    def _emit(self, event: dict[str, Any]) -> None:
        event.setdefault("agent", self.agent_label)
        self._sink(event)


def _safe_json(value: Any) -> Any:
    """Make a value safe to serialise, replacing anything exotic with text."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(key): _safe_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_safe_json(item) for item in value]
    return repr(value)
