"""Cypher write fragments shared by the record writer and the bulk ingester.

Both paths merge vertices by the same natural keys and both attach spatial
edges. Keeping the fragments here stops the two writers from drifting apart.
"""

from __future__ import annotations

from typing import Final

POLITY_KEY: Final = "adm0_a3"
PRIOGRID_KEY: Final = "gid"
H3_KEY: Final = "h3_index"

__all__ = [
    "DELETE_ASSET_EDGES",
    "DELETE_POLITY_H3_EDGES",
    "DELETE_POLITY_PRIOGRID_EDGES",
    "H3_KEY",
    "LINK_ASSET_H3",
    "LINK_ASSET_POLITY",
    "LINK_ASSET_PRIOGRID",
    "LINK_POINT_H3",
    "LINK_POINT_PRIOGRID",
    "LINK_WHERE_POINT",
    "LINK_WHERE_POLITY",
    "POLITY_H3_EDGES",
    "POLITY_KEY",
    "POLITY_PRIOGRID_EDGES",
    "PRIOGRID_KEY",
    "UPSERT_DATA",
    "UPSERT_H3",
    "UPSERT_POINT",
    "UPSERT_POLITY",
    "UPSERT_PRIOGRID",
    "UPSERT_SPATIAL_ASSET",
    "upsert_rows",
]


def upsert_rows(label: str, *keys: str) -> str:
    """Return a bulk MERGE keyed by ``keys`` that merges every row property."""
    match = ", ".join(f"{key}: row.{key}" for key in keys)
    return f"UNWIND $rows AS row MERGE (n:{label} {{{match}}}) SET n += row"


UPSERT_POLITY: Final = upsert_rows("Polity", POLITY_KEY)
UPSERT_PRIOGRID: Final = upsert_rows("Priogrid", PRIOGRID_KEY)
UPSERT_H3: Final = upsert_rows("H3Cell", H3_KEY)
UPSERT_POINT: Final = "MERGE (p:Point {lat: $lat, lon: $lon})"
UPSERT_DATA: Final = "MERGE (d:Data {identity_key: $key}) SET d += $props"
UPSERT_SPATIAL_ASSET: Final = (
    "UNWIND $rows AS row MERGE (a:SpatialAsset {identity_key: row.identity_key}) SET a += row"
)

LINK_WHERE_POINT: Final = (
    "MATCH (d:Data {identity_key: $key}), (p:Point {lat: $lat, lon: $lon}) MERGE (d)-[:where]->(p)"
)
LINK_WHERE_POLITY: Final = (
    "MATCH (d:Data {identity_key: $key}), (c:Polity {adm0_a3: $adm0_a3}) MERGE (d)-[:where]->(c)"
)
DELETE_ASSET_EDGES: Final = (
    "UNWIND $keys AS key MATCH (a:SpatialAsset {identity_key: key})-[r:located_in]->() DELETE r"
)
LINK_ASSET_POLITY: Final = (
    "UNWIND $rows AS row MATCH (a:SpatialAsset {identity_key: row.asset_key}), "
    "(p:Polity {adm0_a3: row.key}) CREATE (a)-[r:located_in]->(p) "
    "SET r.share = row.share, r.is_dominant = row.is_dominant, "
    "r.overlap_area_km2 = row.overlap_area_km2, r.match = row.match, "
    "r.approximate = row.approximate"
)
LINK_ASSET_PRIOGRID: Final = (
    "UNWIND $rows AS row MATCH (a:SpatialAsset {identity_key: row.asset_key}), "
    "(g:Priogrid {gid: row.key}) CREATE (a)-[r:located_in]->(g) "
    "SET r.share = row.share, r.is_dominant = row.is_dominant, "
    "r.overlap_area_km2 = row.overlap_area_km2, r.match = row.match, "
    "r.approximate = row.approximate"
)
LINK_ASSET_H3: Final = (
    "UNWIND $rows AS row MATCH (a:SpatialAsset {identity_key: row.asset_key}), "
    "(h:H3Cell {h3_index: row.key}) CREATE (a)-[r:located_in]->(h) "
    "SET r.share = row.share, r.is_dominant = row.is_dominant, "
    "r.overlap_area_km2 = row.overlap_area_km2, r.match = row.match, "
    "r.approximate = row.approximate, r.resolution = row.resolution"
)
LINK_POINT_PRIOGRID: Final = (
    "MATCH (p:Point {lat: $lat, lon: $lon}), (g:Priogrid {gid: $gid}) MERGE (p)-[:located_in]->(g)"
)
LINK_POINT_H3: Final = (
    "MATCH (p:Point {lat: $lat, lon: $lon}) UNWIND $indexes AS index "
    "MATCH (h:H3Cell {h3_index: index}) MERGE (p)-[:located_in]->(h)"
)

_EDGE_FIELDS: Final = (
    "r.share = row.share, r.is_dominant = row.is_dominant, "
    "r.overlap_area_km2 = row.overlap_area_km2"
)


def polity_edges(target: str, key: str, resolution: str) -> str:
    """Return the bulk CREATE that attaches a polity to one cell type."""
    return (
        f"UNWIND $rows AS row "
        f"MATCH (p:Polity {{{POLITY_KEY}: row.{POLITY_KEY}}}), "
        f"(n:{target} {{{key}: row.{key}}}) "
        f"CREATE (p)-[r:located_in]->(n) "
        f"SET {_EDGE_FIELDS}, r.resolution = {resolution}"
    )


POLITY_PRIOGRID_EDGES: Final = polity_edges("Priogrid", PRIOGRID_KEY, "0.5")
POLITY_H3_EDGES: Final = polity_edges("H3Cell", H3_KEY, "row.resolution")
DELETE_POLITY_PRIOGRID_EDGES: Final = "MATCH (p:Polity)-[r:located_in]->(g:Priogrid) DELETE r"
DELETE_POLITY_H3_EDGES: Final = (
    "DELETE FROM located_in WHERE resolution = {resolution} AND approximate IS NULL BATCH 20000"
)
