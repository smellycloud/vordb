"""Metadata tables, source downloads and the spatial lookup index."""

from __future__ import annotations

import importlib
from typing import Any

from vordb.metadata.index import MetadataIndex, default_index
from vordb.metadata.naturalearth import Download, NaturalEarthSource, checksum
from vordb.metadata.tables import (
    BUILDS,
    POLITIES,
    POLITY_NEIGHBOURS,
    POLITY_PRIOGRID,
    UN_M49,
    build_table,
    h3_cells,
    polity_h3,
    qualified,
)
from vordb.metadata.unm49 import COLUMNS as M49_COLUMNS
from vordb.metadata.unm49 import UnM49Download

__all__ = [
    "BUILDS",
    "M49_COLUMNS",
    "POLITIES",
    "POLITY_NEIGHBOURS",
    "POLITY_PRIOGRID",
    "UN_M49",
    "Download",
    "MetadataIndex",
    "MetadataRetriever",
    "NaturalEarthSource",
    "UnM49Download",
    "build_table",
    "checksum",
    "default_index",
    "h3_cells",
    "polity_h3",
    "qualified",
]


def __getattr__(name: str) -> Any:
    """Resolve ``MetadataRetriever`` lazily to avoid an import cycle."""
    if name == "MetadataRetriever":
        module = importlib.import_module("vordb.retrievers.metadata")
        return module.MetadataRetriever
    raise AttributeError(name)
