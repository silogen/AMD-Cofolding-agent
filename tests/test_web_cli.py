# Copyright Advanced Micro Devices, Inc.
# SPDX-License-Identifier: MIT

"""Smoke tests for the ``dd-web`` command line.

The defaults come from the environment while ``parse_args`` runs, so each test
sets the environment before it calls it.  Run from the repository root::

    python -m pytest tests/test_web_cli.py
"""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from reinvent4_agent.web import cli

WEB_VARIABLES = ("REINVENT4_WEB_HOST", "REINVENT4_WEB_PORT", "REINVENT4_WEB_LOG_LEVEL")


def clear_web_environment(monkeypatch):
    for name in WEB_VARIABLES:
        monkeypatch.delenv(name, raising=False)


def set_web_environment(monkeypatch):
    monkeypatch.setenv("REINVENT4_WEB_HOST", "127.0.0.1")
    monkeypatch.setenv("REINVENT4_WEB_PORT", "9123")
    monkeypatch.setenv("REINVENT4_WEB_LOG_LEVEL", "debug")


def test_an_empty_environment_gives_the_documented_defaults(monkeypatch):
    clear_web_environment(monkeypatch)

    args = cli.parse_args([])

    assert (args.host, args.port, args.log_level) == ("0.0.0.0", 8000, "info")


def test_the_environment_sets_the_address_the_port_and_the_log_level(monkeypatch):
    set_web_environment(monkeypatch)

    args = cli.parse_args([])

    assert (args.host, args.port, args.log_level) == ("127.0.0.1", 9123, "debug")


def test_a_command_line_value_wins_over_the_environment(monkeypatch):
    set_web_environment(monkeypatch)

    args = cli.parse_args(["--host", "10.0.0.5", "--port", "7000", "--log-level", "warning"])

    assert (args.host, args.port, args.log_level) == ("10.0.0.5", 7000, "warning")


def test_an_unknown_log_level_stops_the_command(monkeypatch):
    clear_web_environment(monkeypatch)

    with pytest.raises(SystemExit) as stop:
        cli.parse_args(["--log-level", "chatty"])

    assert stop.value.code == 2


def test_main_gives_the_values_it_parsed_to_uvicorn(monkeypatch):
    pytest.importorskip("fastapi")
    from reinvent4_agent.web import server

    clear_web_environment(monkeypatch)
    calls: list[tuple] = []
    monkeypatch.setitem(
        sys.modules,
        "uvicorn",
        SimpleNamespace(run=lambda app, **options: calls.append((app, options))),
    )
    monkeypatch.setattr(server, "create_app", lambda: "the app")
    monkeypatch.setattr(sys, "argv", ["dd-web", "--host", "10.0.0.5", "--port", "7000", "--log-level", "warning"])

    cli.main()

    assert calls == [("the app", {"host": "10.0.0.5", "port": 7000, "log_level": "warning"})]
