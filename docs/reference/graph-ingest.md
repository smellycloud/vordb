# `vordb.graph.ingest`: `GraphIngester` spatial pre-population

Use `GraphIngester` to pre-populate ArcadeDB with `Polity`, `Priogrid` and
`H3Cell` vertices plus dominant `Polity -[:located_in]-> cell` edges from the
Iceberg metadata tables. It is the bulk spatial path behind
`vordb graph ingest`; normal `Data` writes learn space lazily from records.

## Where it fits

You are here: published Iceberg metadata tables → **`GraphIngester`** → ArcadeDB
spatial vertices and `located_in` edges. See the
[package overview](../overview.md#where-it-fits) and the
[metadata path](../architecture.md#metadata-path-and-iceberg-tables).

Callers: `vordb.cli._run_graph` (command `vordb graph ingest polities|priogrid|
h3|all`) and tests; `vordb-io` spatial metadata prep can call the same methods
through a runtime client. Tests:
[`tests/test_graph_ingest.py`](../../tests/test_graph_ingest.py) and
[`tests/test_cli.py`](../../tests/test_cli.py#L139).

## Try it

Constructor guards run offline; the methods require a live Spark Connect
session and ArcadeDB:

```python
from vordb import GraphIngester
from vordb.errors import ValidationError

try:
    GraphIngester(object(), catalog="")
except ValidationError as exc:
    print(exc)
try:
    GraphIngester(object(), batch_size=0)
except ValidationError as exc:
    print(exc)
```

Expected output:

```text
catalog must not be empty
batch_size must be positive, got 0
```

Live command shape (requires the Compute stack and built metadata tables; it
writes the graph):

```text
vordb metadata build polities --manifest ~/vordb/naturalearth/provenance.json \
  --source s3a://vordb/naturalearth/ne_10m_admin_0_countries/ne_10m_admin_0_countries.shp
vordb graph ingest polities
vordb metadata build priogrid
vordb graph ingest priogrid
vordb metadata build h3 --resolution 3
vordb graph ingest h3 --resolution 3
```

`vordb graph ingest h3 --resolution 3 --edges-only` rebuilds only the r03
dominant edges. Re-running vertex ingest merges by natural key (`MERGE ...
SET +=`); edge ingest deletes the selected edge set and recreates it, so repeat
runs do not duplicate dominant edges.

## Contract

### `IngestResult`

Frozen dataclass: `kind: str` (`"polities"`, `"priogrid"`, `"h3"`,
`"polity_priogrid"`, `"polity_h3"`), `count: int`, `resolution: int | None =
None`, `unit: str = "vertices"` (edge results set `unit="edges"`). CLI uses
`kind`/`resolution`/`count`/`unit` to print summary lines.

### `GraphIngester(client, spark=None, *, catalog="vordb", batch_size=10_000, edge_batch_size=5_000)`

Constructor validates non-empty `catalog`, positive `batch_size` and
`edge_batch_size` (`ValidationError`). `spark` is optional until a method that
needs Spark is called; it must satisfy `SparkLike` (`sql` and
`createDataFrame`). `catalog` qualifies Iceberg tables via
`metadata.tables.qualified`.

| Method | Behavior and contract |
| --- | --- |
| `ingest_polities() -> list[IngestResult]` | Queries `metadata.polities` left-joined with `metadata.polity_neighbours` (neighbours aggregated in both directions, sorted; missing → `array()`/`0`), collects rows, strips text, drops `-99`/`-099`/empty and `None`, renames `un_a3` to `un_m49`, and upserts `Polity` vertices in `batch_size` chunks. Raises `ValidationError` with a build-command hint when Spark is absent, the table is missing or no rows result. Returns one `IngestResult("polities", written)`. |
| `ingest_priogrid() -> list[IngestResult]` | Calls `_require_polities` (`ValidationError` naming `vordb graph ingest polities` if none), requires non-empty dominant assignments, generates all `Priogrid.cell_count` (259,200) cells with `Priogrid(gid).properties()`, upserts them in `batch_size` chunks, then rebuilds dominant edges. Returns `[IngestResult("priogrid", vertices), IngestResult("polity_priogrid", edges, unit="edges")]`. |
| `ingest_h3(resolution) -> list[IngestResult]` | Validates `0..6` (`ValidationError`), requires polities, domain table `metadata.h3_cells_rXX` and assignments `metadata.polity_h3_rXX` non-empty; reads domain in buckets `ceil(total / 1_000_000)` using `pmod(xxhash64(h3_index), buckets) = bucket`, computes geometry via Sedona `ST_H3ToGeom`, centroid and WKT in Spark, streams rows with `toLocalIterator()`, upserts `H3Cell` chunks, then rebuilds that level's dominant edges. Returns `[IngestResult("h3", vertices, resolution), IngestResult("polity_h3", edges, resolution, unit="edges")]`. |
| `ingest_h3_edges(resolution) -> IngestResult` | Validates resolution, requires polities and assignment table, calls the edge rebuild without touching cell vertices. Returns `IngestResult("polity_h3", edges, resolution, unit="edges")`. |
| `ingest_all(resolutions) -> list[IngestResult]` | Runs polities, then priogrid, then `ingest_h3` for each requested resolution in order and concatenates results. |

Edge rebuild details (`_ingest_edges`):

- Counts dominant rows (`is_dominant AND adm0_a3 IS NOT NULL`) in the Iceberg
  table; zero/missing raises `ValidationError` with build hint.
- Deletes existing edges for that level before writing: priogrid executes
  `DELETE_POLITY_PRIOGRID_EDGES` through `command`; H3 executes
  `DELETE_POLITY_H3_EDGES.format(resolution=N)` through `sql` (SQL
  `DELETE ... BATCH 20000`, `approximate IS NULL` so asset anchors are not
  deleted).
- Fetches edge rows from Spark in 20,000-row buckets (`_EDGE_FETCH_ROWS`) using
  `xxhash64` over `gid` or `h3_index` to keep each Spark Connect action bounded
  and short-lived. This is separate from H3 cell vertex reads (1,000,000-row
  buckets).
- Creates edges in `edge_batch_size` chunks via `POLITY_PRIOGRID_EDGES` or
  `POLITY_H3_EDGES` with `adm0_a3`, cell key, `resolution` (H3), `share`,
  `is_dominant`, `overlap_area_km2`.
- Missing Iceberg tables are detected from Spark exceptions containing
  `TABLE_OR_VIEW_NOT_FOUND` or `Table or view not found` and converted to
  `ValidationError` with the build hint.

Spark read columns for polities map to vertex properties; `adm0_a3`, `name`,
identifiers, continent/region fields, bbox and `area_km2` are copied when
present. Only `neighbours` and `neighbour_count` are computed from the
neighbour table; polities must be ingested before grids because graph edge
`MATCH` clauses require Polity vertices.

## What to avoid

- **Do not run `ingest_priogrid` or `ingest_h3` on a graph without Polity
  vertices.** Both raise `ValidationError` with the command to run first;
  `MATCH` on missing polities would otherwise create zero edges silently.
- **Do not pass `--edges-only` for non-H3 kinds.** The CLI raises
  `ValidationError("--edges-only is only valid with h3")`; use it only to
  rebuild H3 edges after metadata share refresh.
- **Do not raise `batch_size`/`edge_batch_size` beyond what ArcadeDB memory or
  Spark result size can handle.** H3 r06 has ~14.1M cells and multi-GB WKT;
  vertex reads stay in 1M-cell buckets and edge reads in 20k-row buckets for
  memory/Connect reasons. Increasing buckets/params should be a deliberate
  measured change.
- **Do not use plain `pmod(h3_index, N)` buckets.** H3 indexes at one
  resolution share low bits, so powers-of-two put almost every row in one
  bucket; use `xxhash64` as the code does.
- **Do not delete or rewrite H3 cell vertices for an edge-only refresh.** Use
  `ingest_h3_edges`; the CLI's `--edges-only` path does exactly that.

## Extend or change it

- Add a new spatial layer by adding metadata tables and builders, then an
  `ingest_*` method following the same order: require prerequisite vertices,
  require non-empty source table, bucket reads, upsert vertices, rebuild edges
  through shared `graph.cypher` fragments, return `IngestResult`s and update
  CLI `kind` choices/printing.
- If changing bucket sizes or predicates, update the bucket tests in
  [`tests/test_graph_ingest.py`](../../tests/test_graph_ingest.py) (for example
  `H3ChunkTest`) and verify with a small Spark session first.
- Regression tests: [`tests/test_graph_ingest.py`](../../tests/test_graph_ingest.py)
  covers polity mapping/writes, Spark/table hints, priogrid vertices and
  dominant edges, H3 chunks and geometry, edges-only skip, resolution range
  and missing-table errors.

Next: read spatial metadata through [Metadata index](metadata-index.md) or see
the source tables in [Metadata build](metadata-build.md).
