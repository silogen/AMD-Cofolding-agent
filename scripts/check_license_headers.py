#!/usr/bin/env python3
# Copyright Advanced Micro Devices, Inc.
# SPDX-License-Identifier: MIT
"""Verify, and optionally insert, the AMD license header on tracked files.

    python3 scripts/check_license_headers.py         # report gaps, exit 1 if any
    python3 scripts/check_license_headers.py --fix   # insert where missing

Standard library only, by design: the CI runner image ships python3 but no pip,
so this runs with no install step and no network access.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from typing import NamedTuple

COPYRIGHT = "Copyright Advanced Micro Devices, Inc."
SPDX = "SPDX-License-Identifier: MIT"


class Style(NamedTuple):
    """How the two header lines are wrapped for a given file type."""

    prefix: str
    opener: str = ""
    closer: str = ""


HASH = Style("# ")
SLASH = Style("// ")
BLOCK_C = Style(" * ", "/*", " */")
BLOCK_XML = Style("", "<!--", "-->")

STYLE_BY_SUFFIX = {
    **{s: HASH for s in (".py", ".sh", ".bash", ".yml", ".yaml", ".toml",
                         ".conf", ".def", ".ps1", ".sbatch", ".cfg", ".ini")},
    **{s: SLASH for s in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")},
    **{s: BLOCK_C for s in (".css", ".scss")},
    **{s: BLOCK_XML for s in (".html", ".svg", ".xml", ".md")},
}

STYLE_BY_NAME = {"Dockerfile": HASH, "Makefile": HASH}

# Deliberately out of scope. JSON has no comment syntax at all, so package.json and
# the tsconfigs physically cannot carry a header. The rest are data fixtures,
# dependency manifests, or repo metadata rather than authored source.
SKIP_SUFFIXES = {".json", ".txt", ".pdb", ".cif", ".lock", ".template"}
SKIP_NAMES = {"LICENSE", ".gitignore", ".dockerignore", ".gitattributes"}


def style_for(path: str) -> Style | None:
    name = path.rsplit("/", 1)[-1]
    if name in SKIP_NAMES or name in STYLE_BY_NAME:
        return STYLE_BY_NAME.get(name)
    suffix = name[name.rfind("."):] if "." in name else ""
    if suffix in SKIP_SUFFIXES:
        return None
    return STYLE_BY_SUFFIX.get(suffix)


def header(style: Style) -> str:
    lines = [style.opener] if style.opener else []
    lines += [f"{style.prefix}{COPYRIGHT}".rstrip(), f"{style.prefix}{SPDX}".rstrip()]
    if style.closer:
        lines.append(style.closer)
    return "\n".join(lines) + "\n"


def insertion_point(lines: list[str]) -> int:
    """First line index the header may occupy without breaking the file."""
    if not lines:
        return 0
    i = 0
    if lines[0].startswith("#!"):
        i = 1
        # SLURM stops reading directives at the first non-#SBATCH line, so the
        # header has to go after the whole block rather than right under the shebang.
        while i < len(lines) and lines[i].startswith("#SBATCH"):
            i += 1
    elif lines[0].lstrip().startswith(("<?xml", "<!DOCTYPE")):
        i = 1
    return i


def tracked_files() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], capture_output=True, text=True, check=True
    ).stdout
    return [p for p in out.split("\0") if p]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fix", action="store_true", help="insert missing headers")
    args = parser.parse_args()

    missing = []
    for path in tracked_files():
        style = style_for(path)
        if style is None:
            continue
        try:
            text = open(path, encoding="utf-8").read()
        except (OSError, UnicodeDecodeError):
            continue
        if COPYRIGHT in text and SPDX in text:
            continue
        missing.append(path)

        if args.fix:
            lines = text.splitlines(keepends=True)
            at = insertion_point(lines)
            block = header(style)
            # Keep one blank line between the header and whatever follows.
            if at < len(lines) and lines[at].strip():
                block += "\n"
            lines.insert(at, block)
            open(path, "w", encoding="utf-8").write("".join(lines))

    if not missing:
        print("All in-scope files carry the license header.")
        return 0

    verb = "Added header to" if args.fix else "Missing license header:"
    for path in missing:
        print(f"{verb} {path}")
    print(f"\n{len(missing)} file(s).")
    return 0 if args.fix else 1


if __name__ == "__main__":
    sys.exit(main())
