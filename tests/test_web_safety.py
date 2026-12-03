# Copyright Advanced Micro Devices, Inc.
# SPDX-License-Identifier: MIT

import pytest

from reinvent4_agent.web.safety import contained_path, log_safe


def test_contained_path_accepts_a_file_below_the_root(tmp_path):
    (tmp_path / "a").mkdir()
    assert contained_path(tmp_path, "a", "f.txt") == (tmp_path / "a" / "f.txt").resolve()


@pytest.mark.parametrize("parts", [("..", "x"), ("a/../../x",), ("/etc/passwd",), ("",), ("a", "..", "..")])
def test_contained_path_rejects_paths_outside_the_root(tmp_path, parts):
    assert contained_path(tmp_path, *parts) is None


def test_contained_path_rejects_a_symlink_that_leaves_the_root(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "root"
    root.mkdir()
    (root / "link").symlink_to(outside)
    assert contained_path(root, "link", "f") is None


def test_contained_path_rejects_a_null_byte(tmp_path):
    assert contained_path(tmp_path, "a\0b") is None


def test_log_safe_removes_line_breaks():
    assert log_safe("a\r\nINFO forged\n") == "aINFO forged"
    assert log_safe(ValueError("x\ny")) == "xy"
