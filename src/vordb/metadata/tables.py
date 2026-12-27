"""Iceberg table names for the ``metadata`` namespace.

Each H3 resolution owns its table, with no parent table above it. Polity
assignments are separate from the cells they cover, so a cell with no polity is
simply absent rather than stored with a null.
"""

from __future__ import annotations

import re

from vordb.errors import ValidationError
from vordb.space import H3_MAX_RESOLUTION

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

NAMESPACE = "metadata"
"""Iceberg namespace holding every spatial table."""

POLITIES = f"{NAMESPACE}.polities"
POLITY_PRIOGRID = f"{NAMESPACE}.polity_priogrid"
POLITY_NEIGHBOURS = f"{NAMESPACE}.polity_neighbours"
UN_M49 = f"{NAMESPACE}.un_m49"
BUILDS = f"{NAMESPACE}.builds"


def h3_cells(resolution: int) -> str:
    """Return the full-domain H3 cell table for one resolution."""
    if not 0 <= resolution <= H3_MAX_RESOLUTION:
        raise ValidationError(f"H3 resolution must be 0-{H3_MAX_RESOLUTION}, got {resolution}")
    return f"{NAMESPACE}.h3_cells_r{resolution:02d}"


_BUILD_SUFFIX = "__build"

__all__ = [
    "BUILDS",
    "NAMESPACE",
    "POLITIES",
    "POLITY_NEIGHBOURS",
    "POLITY_PRIOGRID",
    "UN_M49",
    "build_table",
    "h3_cells",
    "polity_h3",
    "qualified",
]


def polity_h3(resolution: int) -> str:
    """Return the polity-to-H3 table for one resolution.

    Raises:
        ValidationError: The resolution is outside 0-6.
    """
    if not 0 <= resolution <= H3_MAX_RESOLUTION:
        raise ValidationError(f"H3 resolution must be 0-{H3_MAX_RESOLUTION}, got {resolution}")
    return f"{NAMESPACE}.polity_h3_r{resolution:02d}"


def build_table(table: str) -> str:
    """Return the staging table a build writes before publication."""
    return f"{table}{_BUILD_SUFFIX}"


def qualified(table: str, catalog: str) -> str:
    """Return the catalog-qualified name Spark uses.

    Every segment is checked as a SQL identifier, so a name from configuration
    cannot carry a statement into the query.

    Raises:
        ValidationError: The catalog or table name is empty or not an identifier.
    """
    parts = [*catalog.split("."), *table.split(".")]
    for part in parts:
        if not _IDENTIFIER.match(part):
            raise ValidationError(f"Not a SQL identifier: {part!r}")
    return f"{catalog}.{table}"
