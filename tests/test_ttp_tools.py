# Copyright Advanced Micro Devices, Inc.
# SPDX-License-Identifier: MIT

"""Tests for the create_ttp and update_ttp tools and what they make of a target.

A target names its protein by ``protein_sequence`` or by ``structure_path``,
never both.  create_ttp refuses a structure it cannot read a sequence from;
update_ttp stores it with a warning, since the file may be uploaded later.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from reinvent4_mcp.tools import ttp as ttp_tools
from reinvent4_mcp.tools.ttp import _exclusive_target_fields, create_ttp, update_ttp
from reinvent4_mcp.ttp.store import TTPStore

SEQUENCE = "MVLSPADKTNVKAAWGKVGAHAGEYGAEALERMFLSFPTTKTYFPHFDLSH"
CHAIN_A = ["MET", "ALA", "LYS", "GLU", "THR", "ALA", "ALA", "ALA", "LYS", "PHE", "GLU", "ARG", "GLN", "HIS"]
CHAIN_B = ["GLY", "SER", "HIS", "MET", "LEU", "GLU", "ASP", "PRO", "VAL", "ILE", "TRP", "TYR"]
SEQ_B = "GSHMLEDPVIWY"

OBJECTIVES = {"objectives": [{"name": "QED", "type": "native", "component": "QED"}]}


def _pdb(chains: dict[str, list[str]]) -> str:
    lines = ["HEADER    TEST"]
    serial = 1
    for chain, residues in chains.items():
        for resseq, resname in enumerate(residues, 1):
            lines.append(
                f"ATOM  {serial:>5} CA   {resname:>3} {chain}{resseq:>4}    "
                f"{1.0:>8.3f}{2.0:>8.3f}{3.0:>8.3f}{1.0:>6.2f}{20.0:>6.2f}           C"
            )
            serial += 1
    return "\n".join([*lines, "END", ""])


def _ttp(target: dict | None = None, ttp_id: str = "brd4-lead") -> dict:
    data = {"id": ttp_id, "name": "BRD4 lead", "scoring": OBJECTIVES}
    if target is not None:
        data["target"] = target
    return data


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TTPStore:
    ttp_tools.reset_store()
    store = TTPStore(tmp_path / "ttps")
    monkeypatch.setattr("reinvent4_mcp.tools.ttp._get_store", lambda: store)
    return store


@pytest.fixture
def shared(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "shared"
    (root / "uploads").mkdir(parents=True)
    monkeypatch.setenv("IP_SHARED_DIR", str(root))
    (root / "uploads" / "one.pdb").write_text(_pdb({"A": CHAIN_A}))
    (root / "uploads" / "two.pdb").write_text(_pdb({"A": CHAIN_A, "B": CHAIN_B}))
    (root / "uploads" / "ligand_only.pdb").write_text("HETATM    1  C1  LIG A   1       0.000   0.000   0.000  1.00  0.00           C\nEND\n")
    return root


# -- one of sequence and structure -----------------------------------------


def test_a_structure_path_clears_the_sequence():
    updates = {"name": "x", "target": {"structure_path": "uploads/one.pdb"}}
    assert _exclusive_target_fields(updates) == {"name": "x", "target": {"structure_path": "uploads/one.pdb", "protein_sequence": None}}
    # The caller's dict is left as it was.
    assert updates["target"] == {"structure_path": "uploads/one.pdb"}


def test_a_sequence_clears_the_structure_and_its_chain():
    assert _exclusive_target_fields({"target": {"protein_sequence": SEQUENCE}})["target"] == {
        "protein_sequence": SEQUENCE,
        "structure_path": None,
        "structure_chain": None,
    }


@pytest.mark.parametrize("updates", [{}, {"name": "x"}, {"target": None}, {"target": "uploads/one.pdb"}])
def test_updates_without_a_target_object_pass_through(updates):
    assert _exclusive_target_fields(updates) is updates


# -- create_ttp --------------------------------------------------------------


def test_a_profile_on_a_readable_structure_is_created(store, shared):
    result = create_ttp(_ttp({"structure_path": "uploads/two.pdb", "structure_chain": "B"}))
    assert result["status"] == "created"
    assert result["version"] == 1
    stored = store.get("brd4-lead").target
    assert (stored.structure_path, stored.structure_chain, stored.protein_sequence) == ("uploads/two.pdb", "B", None)


@pytest.mark.parametrize(
    "target, reason",
    [
        ({"structure_path": "uploads/gone.pdb"}, "structure_path 'uploads/gone.pdb' not found"),
        ({"structure_path": "uploads/two.pdb"}, "holds several proteins; set structure_chain to one of: A (14 aa), B (12 aa)"),
        ({"structure_path": "uploads/two.pdb", "structure_chain": "C"}, "two.pdb has no protein chain 'C'"),
        ({"structure_path": "uploads/ligand_only.pdb"}, "No protein chain in ligand_only.pdb"),
        ({"structure_path": "../outside.pdb"}, "is outside the shared volume"),
    ],
)
def test_a_profile_whose_structure_gives_no_sequence_is_refused_and_not_stored(store, shared, target, reason):
    result = create_ttp(_ttp(target))
    assert set(result) == {"error"}
    assert result["error"].startswith("Invalid TTP target: ")
    assert reason in result["error"]
    assert store.list_all() == []


# -- update_ttp --------------------------------------------------------------


def test_switching_to_a_structure_that_is_not_there_yet_is_stored_with_a_warning(store, shared):
    create_ttp(_ttp({"protein_sequence": SEQUENCE}))

    result = update_ttp("brd4-lead", {"target": {"structure_path": "uploads/later.pdb"}})

    assert result["status"] == "updated"
    assert result["version"] == 2
    assert result["warning"] == "The target structure cannot be read yet: structure_path 'uploads/later.pdb' not found"
    assert result["ttp"]["target"]["protein_sequence"] is None
    stored = store.get("brd4-lead").target
    assert (stored.structure_path, stored.protein_sequence) == ("uploads/later.pdb", None)


def test_a_readable_structure_or_a_sequence_updates_without_a_warning(store, shared):
    create_ttp(_ttp({"protein_sequence": SEQUENCE}))

    to_structure = update_ttp("brd4-lead", {"target": {"structure_path": "uploads/two.pdb", "structure_chain": "A"}})
    assert to_structure["status"] == "updated"
    assert "warning" not in to_structure

    back = update_ttp("brd4-lead", {"target": {"protein_sequence": SEQ_B}})
    assert "warning" not in back
    stored = store.get("brd4-lead")
    assert stored.version == 3
    assert (stored.target.protein_sequence, stored.target.structure_path, stored.target.structure_chain) == (SEQ_B, None, None)
