# `vordb.graph.schema`: one idempotent ArcadeDB schema declaration

`statements()` yields every vertex type, property, edge type and index in
dependency order. `SchemaManager.ensure()` applies them safely to an existing
database: it reads `schema:types` first, skips properties that already exist,
and tolerates a concurrent "already exists" refusal from ArcadeDB 26.11.1.

## Where it fits

You are here: database start or `vordb schema ensure` → **`SchemaManager` /
`statements()`** → ArcadeDB types, properties and indexes needed by writers,
readers and ingest. See the [package overview](../overview.md#where-it-fits) and
the [graph schema tables](../architecture.md#graph-schema).

Callers: `Vordb.ensure_schema`, `vordb schema ensure`, `vordb graph ingest`
(before spatial ingest), `vordb-io` schema setup and `vordb-io` source schema
base. Tests: [`tests/test_graph.py`](../../tests/test_graph.py#L77) and
[`tests/test_cli.py`](../../tests/test_cli.py).

## Try it

Offline inspection of the declaration:

```python
from vordb.graph.schema import UNIQUE_INDEXES, VERTEX_TYPES, statements

sql = list(statements())
print(len(VERTEX_TYPES), len(UNIQUE_INDEXES), len(sql))
print(sql[0])
print(sql[-1])
```

Expected output:

```text
6 6 112
CREATE VERTEX TYPE Data IF NOT EXISTS
CREATE INDEX IF NOT EXISTS ON Data (month_id) NOTUNIQUE
```

The list length is the number of declaration statements; it is a stable schema
inventory test in [`tests/test_graph.py`](../../tests/test_graph.py).

## Contract

### Constants

- `VERTEX_TYPES: dict[str, tuple[tuple[str, str], ...]]` declares six vertex
  labels in order: `Data`, `SpatialAsset`, `Point`, `Priogrid`, `H3Cell`,
  `Polity`.
- `DATA_PROPERTIES` — fixed `Data` fields: `identity_key`, `hash_value`,
  `lat`, `lon`, `adm0_a3`, grid stamps (`priogrid_gid`, `h3_r00`..`h3_r06`),
  time fields (`precision`, `year_id`, `month`, `month_id`, `iso_week`,
  `iso_week_year`, `week_id`, `day`, `day_id`), provenance (`dataset`,
  `source`, `comment`, `source_grid`) and governance (`license`, `access_level`,
  `usage_permissions`, `sensitivity`, `retention_policy`, `expiration_date`,
  `owner`).
- `SPATIAL_ASSET_PROPERTIES` — asset payload and provenance fields plus time,
  provenance and governance fields: `asset_id`, `identity_key`, `hash_value`,
  `uri`, `format`, `sha256`, `size_bytes`, `crs`, bbox bounds, `feature_count`,
  `version`, `geometry_source`, `attribution`, `geometry`, `anchor_hash`,
  `anchor_count`, `max_resolution`, `valid_from`, `valid_to`, and the shared
  time/provenance/governance sets.
- `DATA_NAMES: frozenset[str]` — derived from `DATA_PROPERTIES`; used by
  `GraphReader` to reject unknown filter properties.
- `UNIQUE_INDEXES` — `Data(identity_key)`, `SpatialAsset(identity_key)`,
  `Point(lat, lon)`, `Priogrid(gid)`, `H3Cell(h3_index)`, `Polity(adm0_a3)`.
- `SECONDARY_INDEXES` — `Data(hash_value)`, `SpatialAsset(asset_id)`,
  `SpatialAsset(sha256)`, `Data(priogrid_gid)`, `Data(month_id)`.
- `EDGE_TYPES` (module constant) — `where` and `located_in`; no time vertex or
  time edge type exists.
- Additional payload-specific properties (for example UCDP event columns or
  `Point`/`H3Cell` extra properties) are stored without individual `CREATE
  PROPERTY` statements; ArcadeDB accepts undeclared vertex properties, while
  the declared set covers keys, typed filters and indexes.

### `statements() -> Iterator[str]`

Yields in order:

1. `CREATE VERTEX TYPE <label> IF NOT EXISTS` and
   `CREATE PROPERTY <label>.<name> <TYPE>` for every property in
   `VERTEX_TYPES`;
2. `CREATE EDGE TYPE <edge> IF NOT EXISTS` for `where` and `located_in`;
3. `CREATE INDEX IF NOT EXISTS ON <label> (<columns>) UNIQUE` for
   `UNIQUE_INDEXES`;
4. `CREATE INDEX IF NOT EXISTS ON <label> (<columns>) NOTUNIQUE` for
   `SECONDARY_INDEXES`.

The generator itself performs no I/O. Property `CREATE` statements do not
include `IF NOT EXISTS` because ArcadeDB 26.11.1 does not support that syntax
for properties.

### `SchemaManager(client)`

`SchemaManager.ensure() -> int`:

- Queries `SELECT FROM schema:types` through `client.sql` and collects existing
  `(type, property)` pairs from each row's `properties` list. It skips any
  `CREATE PROPERTY` statement whose pair already exists; all other statements
  run in generator order.
- Returns the number of statements that executed without an already-exists
  error. Statements skipped by introspection do not count.
- If `client.sql` raises `ConnectionError` whose lowercase message contains
  `"already exist"` or `"duplicat"`, the statement is treated as already
  applied and not counted; any other `ConnectionError` propagates. This handles
  a concurrent schema writer racing between introspection and DDL.
- DDL runs through `sql` (`/command` with SQL language), so the ArcadeDB user
  needs `updateSchema`.

### Package exports on `vordb.graph`

`vordb.graph.__all__` re-exports `ArcadeDBClient`, `GraphExecutor`,
`GraphIngester`, `GraphReader`, `GraphWriter`, `IngestReport`, `IngestResult`,
`QueryResult`, `SchemaManager` and `statements` from the graph submodules.
`vordb.__init__` additionally exports `AssetAnchor`, `AssetWriteCounts`,
`AssetWriter` and `IngestReport`; see the [package map](../overview.md#package-map)
for each owning module.

## What to avoid

- **Do not run raw `CREATE PROPERTY` without checking existence.** ArcadeDB
  26.11.1 rejects an existing property with an error that can drop the HTTP
  connection; `SchemaManager.ensure()` is the supported path.
- **Do not remove `schema:types` introspection and keep only error tolerance.**
  Refusals can drop the connection before a useful response; skipping known
  properties prevents that failure in the first place.
- **Do not add a time vertex or rename time columns ad hoc.** Time is
  denormalized on `Data`/`SpatialAsset`; schema tests and retriever schemas
  depend on the names in `_TIME_PROPERTIES`.
- **Do not weaken unique indexes to non-unique for convenience.** Writers rely
  on unique keys for `MERGE` identity, point anchors and polity/cell anchors.
- **Do not edit `VERTEX_TYPES` without checking `GraphWriter`, `GraphIngester`,
  `AssetWriter` and schema tests.** New required keys must be written by all
  producers.

## Extend or change it

- Add a vertex property to the matching tuple (`DATA_PROPERTIES`,
  `SPATIAL_ASSET_PROPERTIES`, or `VERTEX_TYPES[...]`), update any fixture
  property lists in writers/ingesters, and add a statement/ensure test.
- Add an index to `UNIQUE_INDEXES` or `SECONDARY_INDEXES`; keep the
  `(label, (columns...))` shape and remember the leading column order.
- Change `SchemaManager.ensure` only with tests for existing-property skipping,
  tolerated already-exists errors and propagation of other connection errors;
  see [`tests/test_graph.py`](../../tests/test_graph.py).
- Regression tests: [`tests/test_graph.py`](../../tests/test_graph.py) covers
  declarations, tolerant ensure, skipping existing properties, propagation of
  other errors and running every statement.

Next: see how writers use these fragments in [Cypher fragments](graph-cypher.md).
