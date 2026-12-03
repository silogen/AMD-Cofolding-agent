# Copyright Advanced Micro Devices, Inc.
# SPDX-License-Identifier: MIT

"""Guards for values that come from the browser: file paths, content types and log text."""

from __future__ import annotations

import os
from pathlib import Path


def contained_path(root: str | os.PathLike[str], *parts: str) -> Path | None:
    """Join *parts* onto *root*; return the real path, or None if it leaves *root*.

    Symbolic links, ``..`` and absolute parts are resolved before the check.
    The root itself is not accepted, only paths below it.
    """
    try:
        base = os.path.realpath(root)
        full = os.path.realpath(os.path.join(base, *parts))
    except (OSError, ValueError):
        return None
    if not full.startswith(base + os.sep):
        return None
    return Path(full)


def is_json(content_type: str | None) -> bool:
    """Whether a Content-Type header names JSON, whatever its parameters.

    A cross-site form or fetch can send text/plain without a preflight, but
    not application/json, so a JSON route must refuse every other type.
    """
    return (content_type or "").split(";", 1)[0].strip().lower() == "application/json"


def log_safe(value: object) -> str:
    """Text of *value* without line breaks, so it cannot forge a log line."""
    return str(value).replace("\r", "").replace("\n", "")
