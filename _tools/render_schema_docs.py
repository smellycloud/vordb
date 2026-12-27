#!/usr/bin/env python3
"""Render the retriever schemas into literal MetadataRetriever docstrings."""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path
from typing import Any

PACKAGE_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE_ROOT / "src"))

from vordb.retrievers import schemas  # noqa: E402

MODULE = PACKAGE_ROOT / "src" / "vordb" / "retrievers" / "metadata.py"
SCHEMAS: dict[str, Any] = {
    "polities": schemas.POLITIES_DOC_SCHEMA,
    "un_m49": schemas.UN_M49_SCHEMA,
    "priogrids": schemas.PRIOGRIDS_SCHEMA,
    "h3_cells": schemas.H3_CELLS_SCHEMA,
    "priogrid_polity_assignments": schemas.PRIOGRID_PANEL_DOC_SCHEMA,
    "h3_polity_assignments": schemas.H3_PANEL_DOC_SCHEMA,
    "polity_priogrids": schemas.POLITY_PRIOGRID_DOC_SCHEMA,
    "polity_h3": schemas.POLITY_H3_DOC_SCHEMA,
    "polity_neighbours": schemas.NEIGHBOURS_DOC_SCHEMA,
}


def expected_docstring(summary: str, name: str) -> str:
    """Return the literal docstring body for one method."""
    return f"{summary}\n\n{schemas.schema_doc(SCHEMAS[name])}"


def retriever_methods(tree: ast.Module) -> dict[str, ast.FunctionDef]:
    """Return MetadataRetriever methods by name."""
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "MetadataRetriever":
            return {item.name: item for item in node.body if isinstance(item, ast.FunctionDef)}
    raise RuntimeError("MetadataRetriever class not found")


def docstring_node(function: ast.FunctionDef) -> ast.Expr:
    """Return the docstring expression of a function."""
    first = function.body[0]
    if not (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)):
        raise TypeError(f"{function.name} has no docstring")
    if not isinstance(first.value.value, str):
        raise TypeError(f"{function.name} has no string docstring")
    return first


def line_offsets(source: str) -> list[int]:
    """Return the absolute offset of every line start."""
    offsets = [0]
    for line in source.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(line))
    return offsets


def render(source: str) -> str:
    """Return the source with every schema docstring replaced."""
    tree = ast.parse(source)
    offsets = line_offsets(source)
    edits: list[tuple[int, int, str]] = []
    for name, function in retriever_methods(tree).items():
        if name not in SCHEMAS:
            continue
        node = docstring_node(function)
        end_lineno = node.end_lineno
        end_col = node.end_col_offset
        if end_lineno is None or end_col is None:
            raise ValueError(f"{name} has no end position")
        current = ast.get_docstring(function, clean=True) or ""
        summary = current.splitlines()[0] if current else name
        indent = " " * node.col_offset
        table = "\n".join(
            f"{indent}{line}" if line else ""
            for line in schemas.schema_doc(SCHEMAS[name]).splitlines()
        )
        text = f'"""{summary}\n\n{table}\n{indent}"""'
        start = offsets[node.lineno - 1] + node.col_offset
        end = offsets[end_lineno - 1] + end_col
        edits.append((start, end, text))
    for start, end, text in sorted(edits, reverse=True):
        source = source[:start] + text + source[end:]
    lines = [line for line in source.splitlines() if "@frame_doc(" not in line]
    return "\n".join(lines) + "\n"


def stale_methods(source: str) -> list[str]:
    """Return the methods whose docstring differs from the rendered table."""
    tree = ast.parse(source)
    stale: list[str] = []
    for name, function in retriever_methods(tree).items():
        if name not in SCHEMAS:
            continue
        current = ast.get_docstring(function, clean=True) or ""
        summary = current.splitlines()[0] if current else name
        if current != expected_docstring(summary, name):
            stale.append(name)
    return stale


def main() -> None:
    """Rewrite the docstrings, or check that they are current."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail when a docstring is stale.")
    args = parser.parse_args()
    source = MODULE.read_text()
    if args.check:
        stale = stale_methods(source)
        if stale:
            raise SystemExit("stale schema docstrings: " + ", ".join(stale))
        print("schema docstrings are current")
        return
    MODULE.write_text(render(source))
    print(f"updated {MODULE}")


if __name__ == "__main__":
    main()
