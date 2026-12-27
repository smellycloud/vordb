# `vordb.graph.cypher`: shared ArcadeDB write fragments

This module is the single place for vertex merge keys, upsert fragments and
polity/asset edge statements used by `GraphWriter`, `GraphIngester` and
`AssetWriter`. Keeping the fragments here stops the record writer and bulk
ingester from drifting apart on key fields or edge properties.

## Where it fits

You are here: graph write modules → **statement constants and helpers** →
`GraphExecutor.command` / `sql` → ArcadeDB. See the
[package overview](../overview.md#where-it-fits).

Callers: `graph.writer` (`UPSERT_DATA`, `UPSERT_POINT`, `UPSERT_*`,
`LINK_WHERE_*`, `LINK_POINT_*`), `graph.ingest` (`UPSERT_POLITY`,
`UPSERT_PRIOGRID`, `UPSERT_H3`, `POLITY_*_EDGES`, `DELETE_POLITY_*_EDGES`),
`graph.asset_writer` (`UPSERT_SPATIAL_ASSET`, asset delete/link fragments).
`vordb-io.writer.BatchWriter` defines its own parameterized variants with
`UNWIND $rows` but follows the same keys and edge properties. Tests:
[`tests/test_graph.py`](../../tests/test_graph.py) and
[`tests/test_graph_ingest.py`](../../tests/test_graph_ingest.py) assert the
statement fragments and their order.

## Try it

```python
from vordb.graph.cypher import (
    DELETE_POLITY_H3_EDGES,
    UPSERT_POLITY,
    polity_edges,
    upsert_rows,
)

print(upsert_rows("Thing", "id"))
print(UPSERT_POLITY)
print(DELETE_POLITY_H3_EDGES.format(resolution=6))
print("res" in polity_edges("H3Cell", "h3_index", "row.resolution"))
```

Expected output:

```text
UNWIND $rows AS row MERGE (n:Thing {id: row.id}) SET n += row
UNWIND $rows AS row MERGE (n:Polity {adm0_a3: row.adm0_a3}) SET n += row
DELETE FROM located_in WHERE resolution = 6 AND approximate IS NULL BATCH 20000
True
```

These statements are plain strings; nothing executes until a client `command`
or `sql` call receives them.

## Contract

### Key constants

- `POLITY_KEY = "adm0_a3"`, `PRIOGRID_KEY = "gid"`, `H3_KEY = "h3_index"`.

### `upsert_rows(label: str, *keys: str) -> str`

Returns an `UNWIND $rows AS row MERGE (n:<label> {key: row.key, ...}) SET n +=
row` statement. Every key becomes a merge property; `SET n += row` merges all
row properties onto the vertex. Used by `UPSERT_POLITY`, `UPSERT_PRIOGRID` and
`UPSERT_H3`.

### `polity_edges(target: str, key: str, resolution: str) -> str`

Returns an `UNWIND $rows AS row MATCH (p:Polity ...), (n:<target> ...) CREATE
(p)-[r:located_in]->(n) SET r.share = ..., r.is_dominant = ...,
r.overlap_area_km2 = ..., r.resolution = <resolution>` statement. `target` and
`key` are trusted identifiers supplied by module constants; `resolution` is
the literal expression embedded for the edge property (for H3 it is
`row.resolution`, for Priogrid `"0.5"`). Do not pass user input.

### Upsert fragments

| Constant | Statement shape |
| --- | --- |
| `UPSERT_POLITY` | Bulk MERGE `Polity` keyed by `adm0_a3` |
| `UPSERT_PRIOGRID` | Bulk MERGE `Priogrid` keyed by `gid` |
| `UPSERT_H3` | Bulk MERGE `H3Cell` keyed by `h3_index` |
| `UPSERT_POINT` | Single `MERGE (p:Point {lat: $lat, lon: $lon})` |
| `UPSERT_DATA` | Single `MERGE (d:Data {identity_key: $key}) SET d += $props` |
| `UPSERT_SPATIAL_ASSET` | Bulk MERGE `SpatialAsset` keyed by `identity_key`, `SET a += row` |

### Relationship fragments

| Constant | Purpose |
| --- | --- |
| `LINK_WHERE_POINT` | `MATCH` Data and Point by key, `MERGE (d)-[:where]->(p)` |
| `LINK_WHERE_POLITY` | `MATCH` Data and Polity by `adm0_a3`, `MERGE where` |
| `LINK_POINT_PRIOGRID` | `MATCH` Point and Priogrid, `MERGE (p)-[:located_in]->(g)` |
| `LINK_POINT_H3` | `MATCH` Point, `UNWIND $indexes` as index, `MATCH` H3, `MERGE located_in` |
| `DELETE_ASSET_EDGES` | Delete only `located_in` edges from listed `SpatialAsset` keys |
| `LINK_ASSET_POLITY` / `LINK_ASSET_PRIOGRID` | `CREATE (a)-[r:located_in]->(...)` with `share`, `is_dominant`, `overlap_area_km2`, `match`, `approximate` |
| `LINK_ASSET_H3` | Same asset edge plus `r.resolution = row.resolution` |
| `POLITY_PRIOGRID_EDGES` | Bulk `CREATE` dominant Polity → Priogrid edges with `r.resolution = "0.5"` |
| `POLITY_H3_EDGES` | Bulk `CREATE` dominant Polity → H3Cell edges with `r.resolution = row.resolution` |
| `DELETE_POLITY_PRIOGRID_EDGES` | Cypher `MATCH (p:Polity)-[r:located_in]->(g:Priogrid) DELETE r` |
| `DELETE_POLITY_H3_EDGES` | SQL template `DELETE FROM located_in WHERE resolution = {resolution} AND approximate IS NULL BATCH 20000` |

Use `DELETE_POLITY_H3_EDGES.format(resolution=<0-6>)` before rebuilding one H3
level's edges. Polity-priogrid edges carry fractional resolution `0.5`;
`approximate IS NULL` excludes asset anchors, which set `approximate` to a
boolean, and matches only bulk polity edges. Graph ingest calls the SQL delete
for H3 because a single Cypher delete over millions of edges did not complete
reliably; delete-and-create in batches replaced slow relationship `MERGE`
(about 35 seconds versus over 15 minutes for 224k edges in the recorded build).

## What to avoid

- **Do not interpolate untrusted labels, keys or column names.** The builder
  helpers assume identifiers come from module constants or validated schema
  code; use bound parameters for values.
- **Do not add a new vertex merge statement outside this module.** Update the
  shared fragment instead so writer and ingester use identical natural keys.
- **Do not use `MERGE` for asset `located_in` edges.** Assets intentionally
  delete their own edges and `CREATE` fresh ones with edge properties; `MERGE`
  would not refresh changed properties.
- **Do not replace the H3 SQL batch delete with one Cypher delete over the
  whole level.** Keep the resolution-filtered SQL delete (and `approximate IS
  NULL` predicate) to bound memory and avoid deleting asset anchors.
- **Do not run `DELETE_POLITY_PRIOGRID_EDGES` while another writer is adding
  polity-priogrid edges.** Delete and recreate are separate statements; ingest
  should own the graph update window.

## Extend or change it

- Add a new edge or vertex fragment here with module constants, add it to
  `__all__`, and update callers and tests in
  [`tests/test_graph.py`](../../tests/test_graph.py),
  [`tests/test_graph_ingest.py`](../../tests/test_graph_ingest.py) or
  [`tests/test_assets.py`](../../tests/test_assets.py).
- Change a key name in `POLITY_KEY`, `PRIOGRID_KEY` or `H3_KEY` only alongside
  the matching `Space`/`Data` property names and `graph/schema.py` declarations.
- Regression tests assert the upsert statements and order (Point before links),
  asset edge creation, bulk polity edge creation and delete statements.

Next: see the writers that import these fragments in [Graph writes](graph-writes.md),
[Graph ingest](graph-ingest.md) and [Assets](assets.md).
