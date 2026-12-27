# `vordb.metadata.build`: `MetadataBuilder` and Iceberg publication

`MetadataBuilder` turns downloaded Natural Earth and UN M49 sources into
Iceberg metadata tables through Spark Connect. Every build writes a
`<table>__build` staging table, verifies it holds rows, then drops the
published table and renames staging into place with an unqualified destination;
the build is recorded in `metadata.builds`.

## Where it fits

You are here: verified sources (`Download`, M49 rows) → **Spark SQL builds and
`publish`** → Iceberg `metadata.*` tables → [Metadata index](metadata-index.md),
[MetadataRetriever](metadata-retriever.md) and [GraphIngester](graph-ingest.md).
See the [package overview](../overview.md#where-it-fits) and
[metadata path](../architecture.md#metadata-path-and-iceberg-tables).

Callers: `metadata.commands.build_*` and CLI `vordb metadata build`; tests use
scripted Spark doubles. Tests:
[`tests/test_metadata_build.py`](../../tests/test_metadata_build.py) and
[`tests/test_metadata_commands.py`](../../tests/test_metadata_commands.py).

## Try it

Offline with a recording Spark double to show publication order and the
unqualified rename destination:

```python
from vordb.metadata.build import BuildResult, publish


class FakeSpark:
    def __init__(self) -> None:
        self.sqls: list[str] = []

    def sql(self, statement: str) -> None:
        self.sqls.append(statement)

    def createDataFrame(self, rows, schema):
        return None


spark = FakeSpark()
publish(spark, "vordb", "metadata.polities")
print(spark.sqls)
print(BuildResult("metadata.polities", 258, "run-1"))
```

Expected output:

```text
['DROP TABLE IF EXISTS vordb.metadata.polities', 'ALTER TABLE vordb.metadata.polities__build RENAME TO metadata.polities']
BuildResult(table='metadata.polities', rows=258, run_id='run-1')
```

Live builds require Spark Connect and Iceberg; use
`vordb metadata build polities --manifest ~/vordb/naturalearth/provenance.json
--source s3a://vordb/naturalearth/ne_10m_admin_0_countries/ne_10m_admin_0_countries.shp`
or the `build_*` command functions. A stage with zero rows raises
`ValidationError` before publish; a repeat build renames a fresh staging table
over the published name and appends a new row to `metadata.builds`.

## Contract

### `SparkLike` (Protocol)

The slice of `SparkSession` the builders use: `sql(statement: str) -> Any`
(returns a DataFrame-like object) and `createDataFrame(rows: Any, schema: Any)
-> Any`. `GraphIngester` and `BaseRetriever` define similar protocols for their
own slices.

### `BuildResult`

Frozen dataclass: `table: str` (published `metadata.*` table name), `rows:
int` (count in staging at publish time), `run_id: str` (UUID hex generated
after publication, recorded in `metadata.builds`).

### `MetadataBuilder(spark, *, catalog="vordb")`

Constructor raises `ValidationError` for an empty catalog. Methods:

- `build_polities(download: Download, *, source: str | None = None) ->
  list[BuildResult]`: creates/replaces a temporary shapefile view
  `ne_admin0_src` at `source` (or `str(download.shapefile)`), drops and builds
  `metadata.polities__build`, drops and builds
  `metadata.polity_neighbours__build`, then publishes polities and neighbours
  and returns both results. `source` should be an `s3a://` URI the Spark server
  can resolve; a local path only works when Spark shares the filesystem
  namespace.
  - `metadata.polities` selects 19 Natural Earth identifier/name/region
    columns, cleans control/NUL characters (`trim(regexp_replace(...,
    '\p{Cntrl}', ''))`), repairs geometry with `ST_MakeValid`, computes bbox
    with `ST_Envelope`, geodesic `area_km2` via `ST_AreaSpheroid / 1e6`, and
    records `source_version`/`source_checksum`.
  - `metadata.polity_neighbours` builds polygon-boundary pairs where
    `a.adm0_a3 < b.adm0_a3` and geometries intersect, computes
    `ST_LengthSpheroid(ST_Intersection(ST_Boundary(a), ST_Boundary(b)))`,
    stores metres and `shared_border_km`, filters `shared_border_m > 0`, and
    records source version/checksum. Returns those two published results.
- `build_priogrid() -> BuildResult`: drops/creates
  `metadata.polity_priogrid__build` with arithmetic cells (`range(1, 259201)`
  with 0.5° envelopes), intersects each polity **geography** (polities are
  exploded with `ST_Dump` into valid simple parts) using Geography
  `ST_Intersection` → `ST_GeogToGeometry` → `ST_AreaSpheroid`, sums overlap
  area per `(adm0_a3, gid)` against each cell's geographic area, computes
  `overlap_area_km2` (clamped to cell area), `share` (clamped to 1) and
  `is_dominant` (`row_number() OVER (PARTITION BY gid ORDER BY share DESC,
  adm0_a3) = 1`), left-joins every cell so unassigned cells remain with null
  assignment fields, and publishes. Returns the `metadata.polity_priogrid`
  result.
- `build_un_m49(rows: Sequence[Mapping[str, str]]) -> BuildResult`: rejects an
  empty sequence with `ValidationError`; creates `metadata.un_m49__build` with
  15 string columns, inserts rows in 2,000-row batches through
  `createDataFrame` + temp view `un_m49_batch`, and publishes. Returns the
  `metadata.un_m49` result.
- `build_h3(resolution: int, *, overlap: bool | None = None) -> BuildResult`:
  publishes `metadata.polity_h3_rXX`. `overlap=None` means `True`.
  - `overlap=False` builds membership only: stages centroid assignment
    (`ST_H3CellIDs(geometry, resolution, false)` on non-ATA polities, Antarctica
    filled in Python in 30° polar tiles with `h3shape_to_cells` and
    `shapely.contains_xy`), joins the full `metadata.h3_cells_rXX` domain so
    every cell is kept, sets `overlap_area_km2`/`share` null and
    `is_dominant` from assignment rank, publishes, then drops the temporary
    `metadata.h3_assign_rXX` table.
  - `overlap=True` for `resolution < 3` aggregates `metadata.polity_h3_r03`
    overlaps to parents using an in-memory r03→parent map
    (`DERIVED_BASE_RESOLUTION = 3`), recomputes cell areas from the resolution
    domain and publishes `share`/`is_dominant`.
  - `overlap=True` for r03/r04 runs one Spark SQL query (`_h3_create`) joining
    the full domain with exploded polity geographies; wrapped cells use a
    Geography `ST_Intersects` candidate branch and overlap is measured via
    Geography intersection plus `ST_AreaSpheroid`; shares clamp to 1,
    unassigned domain rows keep null assignment columns.
  - `overlap=True` for r05/r06 stages assignment then buckets assigned cells
    into `ceil(count / 500_000)` buckets (`pmod(xxhash64(h3_index), buckets)`),
    intersects each assigned cell with its assigned polity per bucket, inserts
    measured rows, then inserts unassigned domain rows with null shares.
  - Always publishes with `_publish`, which verifies staging count is at least
    1; returns the `metadata.polity_h3` result with `resolution`.
- `build_h3_domain(resolution: int) -> BuildResult`: drops/creates
  `metadata.h3_cells_rXX__build` (`h3_index LONG, resolution INT`), inserts
  every cell in 100,000-row Python batches via `createDataFrame` + temp view
  `h3_domain_batch`, and publishes `metadata.h3_cells_rXX`. Must run before
  `build_h3` for a resolution.

### `publish(spark, catalog, table)`

Drops the published table if it exists
(`DROP TABLE IF EXISTS <catalog>.<table>`) and renames staging with an
**unqualified** destination (`ALTER TABLE <catalog>.<table>__build RENAME TO
<table>`). RustFS S3 Tables rejects staged replacement and the REST catalog
reads a catalog-qualified rename destination as part of the namespace and
refuses it. `_publish` wraps this: checks staging count > 0, calls `publish`,
generates `run_id = uuid4().hex`, ensures `metadata.builds` exists
(`kind STRING, resolution INT, run_id STRING, row_count BIGINT, built_at
TIMESTAMP`) and inserts the build record.

### SQL and geometry rules

- Overlay stays in EPSG:4326; areas use `ST_AreaSpheroid` (WGS84 square
  metres). Never reproject to equal-area CRS and never fall back to planar
  intersection: planar edges join antimeridian vertices the long way and
  misread polar cells.
- Polities explode with `ST_Dump` before Geography intersection; H3 r00-r02
  aggregate r03 because Sedona 1.9.1 S2 intersection can fail on coarse cells
  or multi-component countries.
- r05/r06 bucket keys use `xxhash64(h3_index)`, not plain `pmod(h3_index, N)`
  which collapses same-resolution H3 indexes into one bucket.
- `commands.spark_session()` pins
  `spark.sedona.join.autoBroadcastJoinThreshold=-1`; the broadcast spatial
  index fails on Spark 4.1.4 (`IllegalAccessError` in `IndexSerde`), while the
  shuffled range join is supported.
- Every identifier interpolated into SQL comes from
  `metadata.tables.qualified` or validated constants; literal strings are
  escaped with doubled quotes.

## What to avoid

- **Do not skip `build_h3_domain(resolution)` before `build_h3(resolution)`.**
  The polity H3 queries read `metadata.h3_cells_rXX` (coarse r03 aggregation
  reads the domain for cell areas too); coarse levels (`resolution < 3`) also
  read the published `metadata.polity_h3_r03` table. `commands.build_h3`
  builds r03 domain and polity table first when any coarse level is requested;
  direct builder callers must publish the requested domain and r03 first.
- **Do not publish an empty staging table or rename with a catalog-qualified
  destination.** `publish` drops then renames unqualified; `_publish` rejects
  zero rows with `ValidationError`.
- **Do not change Geography operations to planar or reproject polygons.**
  Keep the `ST_GeomToGeography` → `ST_Intersection` → `ST_GeogToGeometry` →
  `ST_AreaSpheroid` basis and the wrapped-cell candidate branch.
- **Do not use plain `pmod(h3_index, buckets)` or tiled Spark union for
  Antarctica.** Use `xxhash64` buckets and the Python polar fill; previous
  approaches collapsed buckets or restarted the driver.
- **Do not use `MERGE`-style replacement or `CREATE OR REPLACE` on RustFS.**
  Drop and unqualified rename is the supported publication sequence.
- **Do not use Pandera lazy schema validation for retriever outputs later in
  the chain.** `BaseRetriever.checked` keeps `lazy=False` because Spark Connect
  4.1.4 silently accepts wrong columns lazily.

## Extend or change it

- Add a table builder with the same shape: SQL against validated names, write
  `<table>__build`, call `_publish` (or `publish` + record) so empty checks and
  `metadata.builds` stay consistent. Add a fake-Spark test in
  [`tests/test_metadata_build.py`](../../tests/test_metadata_build.py).
- Add a CLI wrapper in `metadata.commands` and choices in `vordb.cli`.
- Regression tests: [`tests/test_metadata_build.py`](../../tests/test_metadata_build.py)
  covers shapefile view ordering, both polity results, neighbour SQL, geometry/
  area/provenance columns, M49 batching and empty rejection, Priogrid
  arithmetic/equal-area/Geography SQL, H3 resolution/Sedona/coarse/overlap/
  bucketing/range rejection, publication order, empty staging rejection,
  build record and catalog validation.

Next: run builds through [Metadata commands](metadata-commands.md), then read
tables via [Metadata index](metadata-index.md).
