"""Graph schema declarations.

One place describes every vertex type, edge type and index. ``statements``
yields idempotent DDL, so ``SchemaManager.ensure`` can run it on every start.

No time vertices exist. ``Data`` carries the temporal properties, ``Point``,
``Priogrid``, ``H3Cell`` and ``Polity`` carry space, and ``where`` /
``located_in`` are the only edge types.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from typing import Final

from vordb.errors import ConnectionError
from vordb.graph.client import GraphExecutor
from vordb.space import H3_MAX_RESOLUTION

__all__ = [
    "DATA_NAMES",
    "DATA_PROPERTIES",
    "SECONDARY_INDEXES",
    "SPATIAL_ASSET_PROPERTIES",
    "UNIQUE_INDEXES",
    "VERTEX_TYPES",
    "SchemaManager",
    "statements",
]

_TIME_PROPERTIES: Final[tuple[tuple[str, str], ...]] = (
    ("precision", "STRING"),
    ("year_id", "INTEGER"),
    ("month", "INTEGER"),
    ("month_id", "INTEGER"),
    ("iso_week", "INTEGER"),
    ("iso_week_year", "INTEGER"),
    ("week_id", "INTEGER"),
    ("day", "INTEGER"),
    ("day_id", "INTEGER"),
)

_GRID_PROPERTIES: Final[tuple[tuple[str, str], ...]] = (
    ("priogrid_gid", "INTEGER"),
    *((f"h3_r{resolution:02d}", "LONG") for resolution in range(H3_MAX_RESOLUTION + 1)),
)

_PROVENANCE_PROPERTIES: Final[tuple[tuple[str, str], ...]] = (
    ("dataset", "STRING"),
    ("source", "STRING"),
    ("comment", "STRING"),
    ("source_grid", "STRING"),
)

_GOVERNANCE_PROPERTIES: Final[tuple[tuple[str, str], ...]] = (
    ("license", "STRING"),
    ("access_level", "STRING"),
    ("usage_permissions", "LIST"),
    ("sensitivity", "STRING"),
    ("retention_policy", "STRING"),
    ("expiration_date", "DATE"),
    ("owner", "STRING"),
)

DATA_PROPERTIES: Final[tuple[tuple[str, str], ...]] = (
    ("identity_key", "STRING"),
    ("hash_value", "STRING"),
    ("lat", "DOUBLE"),
    ("lon", "DOUBLE"),
    ("adm0_a3", "STRING"),
    *_GRID_PROPERTIES,
    *_TIME_PROPERTIES,
    *_PROVENANCE_PROPERTIES,
    *_GOVERNANCE_PROPERTIES,
)

_ASSET_FIELDS: Final[tuple[tuple[str, str], ...]] = (
    ("asset_id", "STRING"),
    ("identity_key", "STRING"),
    ("hash_value", "STRING"),
    # payload metadata
    ("uri", "STRING"),
    ("format", "STRING"),
    ("sha256", "STRING"),
    ("size_bytes", "LONG"),
    ("crs", "STRING"),
    ("min_lon", "DOUBLE"),
    ("min_lat", "DOUBLE"),
    ("max_lon", "DOUBLE"),
    ("max_lat", "DOUBLE"),
    ("feature_count", "LONG"),
    ("version", "STRING"),
    ("geometry_source", "STRING"),
    ("attribution", "STRING"),
)

_ASSET_PROVENANCE: Final[tuple[tuple[str, str], ...]] = (
    ("geometry", "STRING"),
    ("anchor_hash", "STRING"),
    ("anchor_count", "LONG"),
    ("max_resolution", "INTEGER"),
    *_TIME_PROPERTIES,
    ("valid_from", "STRING"),
    ("valid_to", "STRING"),
    *_PROVENANCE_PROPERTIES,
    *_GOVERNANCE_PROPERTIES,
)
SPATIAL_ASSET_PROPERTIES: Final[tuple[tuple[str, str], ...]] = (
    *_ASSET_FIELDS,
    *_ASSET_PROVENANCE,
)

VERTEX_TYPES: Final[dict[str, tuple[tuple[str, str], ...]]] = {
    "Data": DATA_PROPERTIES,
    "SpatialAsset": SPATIAL_ASSET_PROPERTIES,
    "Point": (("lat", "DOUBLE"), ("lon", "DOUBLE")),
    "Priogrid": (
        ("gid", "INTEGER"),
        ("row", "INTEGER"),
        ("col", "INTEGER"),
        ("resolution", "DOUBLE"),
        ("centroid_lat", "DOUBLE"),
        ("centroid_lon", "DOUBLE"),
        ("geometry", "STRING"),
    ),
    "H3Cell": (
        ("h3_index", "LONG"),
        ("resolution", "INTEGER"),
        ("centroid_lat", "DOUBLE"),
        ("centroid_lon", "DOUBLE"),
        ("geometry", "STRING"),
    ),
    "Polity": (
        ("adm0_a3", "STRING"),
        ("name", "STRING"),
        ("neighbours", "LIST"),
        ("neighbour_count", "INTEGER"),
    ),
}

EDGE_TYPES: Final[tuple[str, ...]] = ("where", "located_in")

UNIQUE_INDEXES: Final[tuple[tuple[str, tuple[str, ...]], ...]] = (
    ("Data", ("identity_key",)),
    ("SpatialAsset", ("identity_key",)),
    ("Point", ("lat", "lon")),
    ("Priogrid", ("gid",)),
    ("H3Cell", ("h3_index",)),
    ("Polity", ("adm0_a3",)),
)

SECONDARY_INDEXES: Final[tuple[tuple[str, tuple[str, ...]], ...]] = (
    ("Data", ("hash_value",)),
    ("SpatialAsset", ("asset_id",)),
    ("SpatialAsset", ("sha256",)),
    ("Data", ("priogrid_gid",)),
    ("Data", ("month_id",)),
)

_DATA_NAMES: Final[frozenset[str]] = frozenset(name for name, _ in DATA_PROPERTIES)
DATA_NAMES: Final[frozenset[str]] = _DATA_NAMES


def statements() -> Iterator[str]:
    """Yield every idempotent schema statement in dependency order."""
    for label, properties in VERTEX_TYPES.items():
        yield f"CREATE VERTEX TYPE {label} IF NOT EXISTS"
        for name, kind in properties:
            yield f"CREATE PROPERTY {label}.{name} {kind}"
    for edge in EDGE_TYPES:
        yield f"CREATE EDGE TYPE {edge} IF NOT EXISTS"
    yield from _index_statements(UNIQUE_INDEXES, "UNIQUE")
    yield from _index_statements(SECONDARY_INDEXES, "NOTUNIQUE")


def _index_statements(
    declarations: Sequence[tuple[str, tuple[str, ...]]],
    kind: str,
) -> Iterator[str]:
    for label, properties in declarations:
        columns = ", ".join(properties)
        yield f"CREATE INDEX IF NOT EXISTS ON {label} ({columns}) {kind}"


class SchemaManager:
    """Apply the declared schema to one database."""

    def __init__(self, client: GraphExecutor) -> None:
        """Keep the client used for DDL."""
        self._client = client

    def ensure(self) -> int:
        """Run every statement and return how many changed the schema.

        ArcadeDB 26.11.1 has no ``IF NOT EXISTS`` for properties, so an existing
        property is refused with an "already exists" error. That refusal can
        drop the HTTP connection. ``SELECT FROM schema:types`` returns each
        type's properties, so existing declarations are skipped before any DDL
        runs; a concurrent "already exists" refusal is still tolerated.
        """
        existing = self._existing_properties()
        count = 0
        for statement in statements():
            if self._has_property(statement, existing):
                continue
            try:
                self._client.sql(statement)
            except ConnectionError as exc:
                if not _already_exists(str(exc)):
                    raise
                continue
            count += 1
        return count

    def _existing_properties(self) -> set[tuple[str, str]]:
        """Return the ``(type, property)`` pairs already in the database."""
        rows = self._client.sql("SELECT FROM schema:types").rows
        found: set[tuple[str, str]] = set()
        for row in rows:
            label = str(row.get("name") or "")
            for prop in row.get("properties") or ():
                if isinstance(prop, Mapping) and prop.get("name"):
                    found.add((label, str(prop["name"])))
        return found

    @staticmethod
    def _has_property(statement: str, existing: set[tuple[str, str]]) -> bool:
        """Return whether a ``CREATE PROPERTY`` statement already exists."""
        if not statement.startswith("CREATE PROPERTY "):
            return False
        label, _, name = statement.split()[2].partition(".")
        return (label, name) in existing


def _already_exists(message: str) -> bool:
    lowered = message.lower()
    return "already exist" in lowered or "duplicat" in lowered
