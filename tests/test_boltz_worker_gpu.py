# Copyright Advanced Micro Devices, Inc.
# SPDX-License-Identifier: MIT

"""Which physical GPU a Boltz worker pins itself to.

The pool numbers its devices 0..n-1; a worker must turn its number into an
entry of the device list the service inherited, or it lands on another GPU.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytest.importorskip("fcntl")

_BOLTZ_DIR = Path(__file__).resolve().parent.parent / "services" / "boltz2"
if str(_BOLTZ_DIR) not in sys.path:
    sys.path.insert(0, str(_BOLTZ_DIR))

import boltz_worker  # noqa: E402

GPU_VARIABLES = ("HIP_VISIBLE_DEVICES", "CUDA_VISIBLE_DEVICES", "ROCR_VISIBLE_DEVICES")


@pytest.mark.parametrize(
    "inherited, index, expected",
    [
        ({"HIP_VISIBLE_DEVICES": "5"}, 0, "5"),
        ({"CUDA_VISIBLE_DEVICES": "5,6,7"}, 2, "7"),
        ({"HIP_VISIBLE_DEVICES": "4, 5", "CUDA_VISIBLE_DEVICES": "0,1"}, 1, "5"),
        ({"HIP_VISIBLE_DEVICES": "5"}, 1, "1"),
        ({"ROCR_VISIBLE_DEVICES": "5,6,7"}, 1, "1"),
        ({}, 3, "3"),
    ],
)
def test_a_worker_takes_its_entry_of_the_inherited_device_list(monkeypatch, inherited, index, expected):
    for name in GPU_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    for name, value in inherited.items():
        monkeypatch.setenv(name, value)
    assert boltz_worker.visible_device(index) == expected
