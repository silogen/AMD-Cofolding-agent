# Copyright Advanced Micro Devices, Inc.
# SPDX-License-Identifier: MIT

"""The published weights image stays pinned to the release asset."""

from __future__ import annotations

import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_WORKFLOW = (_ROOT / ".github" / "workflows" / "models.yml").read_text()


def test_weights_release_is_pinned_by_version_and_checksum():
    version = (_ROOT / ".github" / "models" / "VERSION").read_text().strip()
    sha256 = (_ROOT / ".github" / "models" / "SHA256").read_text().strip()
    assert re.fullmatch(r"[a-z0-9][a-z0-9.-]*", version)
    assert re.fullmatch(r"[0-9a-f]{64}", sha256)
    assert "models-${VERSION}" in _WORKFLOW
    assert "dd_agentic_models.zip" in _WORKFLOW
    assert ".github/models/SHA256" in _WORKFLOW


def test_models_image_is_one_layer_per_family():
    dockerfile = (_ROOT / ".github" / "models" / "Dockerfile").read_text()
    assert dockerfile.count("FROM scratch") == 1
    assert "COPY admet /admet" in dockerfile
    assert "COPY retrodmta /retrodmta" in dockerfile


def test_published_models_tags_are_never_overwritten():
    assert "imagetools inspect" in _WORKFLOW
    assert "steps.version.outputs.exists == 'false'" in _WORKFLOW
    assert "cofolding-models:" in _WORKFLOW
