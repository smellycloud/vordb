# `vordb.retrievers.metadata`: `MetadataRetriever` Spark DataFrames

`MetadataRetriever` exposes the Iceberg spatial metadata as validated Spark
DataFrames: polity rows with optional neighbours, UN M49 codes, PRIO-GRID and
H3 domains, full-domain dominant-polity time panels, one-polity panels and
polity-neighbour panels.

## Where it fits

You are here: caller needs a metadata DataFrame or panel → **`MetadataRetriever`
methods** → Spark SQL over `metadata.*` + `BaseRetriever` time cross-joins →
Pandera-validated DataFrame. See the [package overview](../overview.md#where-it-fits)
and the [metadata tables](../architecture.md#metadata-path-and-iceberg-tables).

Callers: the [metadata retrievers guide](../metadata-retrievers.md), `vordb-io`
retrievers and application code. Tests:
[`tests/test_metadata_retriever.py`](../../tests/test_metadata_retriever.py)
covers time panels, schema checks, SQL construction, filtering, join type,
resolution validation and neighbours.

## Try it

Requires Spark Connect and built metadata tables (`vordb metadata build ...`).
Run from `vordb/`.

```python
from vordb import MetadataRetriever, Time

retriever = MetadataRetriever()
frame = retriever.priogrid_polity_assignments(
    Time(year=2024), Time(year=2024), include_unassigned=False
)
print(frame.limit(3).count())
```

Expected output:

```text
3
```

## Contract

`MetadataRetriever()` inherits the `BaseRetriever` constructor
(`spark=None, *, catalog=None, validate=True`) and public helper properties
(`spark`, `catalog`, `table`, `sql`, `read`, `time_key`, `time_rows`,
`time_panel`, `with_time`, `checked`). Its public methods return a PySpark
DataFrame already validated with `self.checked(...)` unless validation was
disabled. Complete column tables with types, nullability and descriptions are
in the method docstrings (kept in sync by `_tools/render_schema_docs.py`) and
in [Retriever schemas](retriever-schemas.md).

### `polities(*, with_neighbours=True) -> DataFrame`

Reads `metadata.polities`. With neighbours, left-joins an aggregation of
`metadata.polity_neighbours` that unions both directions (`polity` and
`neighbour` columns), groups by `adm0_a3`, sorts neighbours and counts pairs,
producing `neighbours` (`array<string>`, missing → empty array) and
`neighbour_count` int (missing → 0). Without neighbours returns the table
unchanged. Validated with `polities_schema(with_neighbours=...)`; see
[Retriever schemas](retriever-schemas.md) for columns. Raises
`ValidationError` if the table shape drifts.

### `un_m49() -> DataFrame`

Reads `metadata.un_m49` and validates `UN_M49_SCHEMA` (15 string columns;
`m49_code` required). Needs built M49 table; `read` uses
`SELECT *`.

### `priogrids() -> DataFrame`

Generates all 259,200 cells arithmetically in Spark from `range(1, 259201)`
(no Iceberg table): `gid`, one-based `row`/`col`, `resolution` (0.5),
`centroid_lat`/`centroid_lon` and WKT `geometry` from
`ST_PolygonFromEnvelope`. Validates `PRIOGRIDS_SCHEMA`; all columns required.

### `h3_cells(resolution: int) -> DataFrame`

Reads `metadata.h3_cells_rXX` and validates `H3_CELLS_SCHEMA` (`h3_index`
long, `resolution` int, required). Out-of-range resolution (outside 0-6)
raises `ValidationError` from `metadata.tables.h3_cells` before reading.

### `priogrid_polity_assignments(start, end, *, include_unassigned=True) -> DataFrame`

Full-domain dominant-polity panel: one row per PRIO-GRID cell per time key in
the inclusive `[start, end]` range. Cells come from arithmetic generation
(`gid`, `centroid_lat`, `centroid_lon`, `resolution`), joined (`LEFT JOIN` by
default; inner `JOIN` when `include_unassigned=False`) to dominant rows from
`metadata.polity_priogrid` (`WHERE is_dominant AND adm0_a3 IS NOT NULL`).
Assignment columns: `adm0_a3` nullable, `share` nullable, `is_dominant`
nullable, `overlap_area_km2` nullable, `dominance_score` computed as
`CASE WHEN adm0_a3 IS NOT NULL THEN coalesce(share, 1.0) END` (dominant share,
or `1.0` for membership-only rows whose `share` is null; `None` for
unassigned cells). Cross-joins `time_panel` and validates
`panel_schema("priogrid_polity_assignments", start.precision)`.

### `h3_polity_assignments(resolution, start, end, *, include_unassigned=True) -> DataFrame`

Validates `resolution` `0..6` (`ValidationError` outside). Full-domain panel
from `metadata.h3_cells_rXX` joined to dominant rows of
`metadata.polity_h3_rXX` with the same `LEFT JOIN`/`JOIN` switch,
`dominance_score`, and time cross join as Priogrid; cells carry `h3_index`,
`resolution`. Validated with
`panel_schema("h3_polity_assignments", start.precision)`. H3 r06 panels are
very large and remain lazy Spark DataFrames.

### `polity_priogrids(adm0_a3, start, end) -> DataFrame`

Normalizes `adm0_a3` through `Polity(adm0_a3=...).adm0_a3` (uppercase validated;
`ValidationError` for bad/empty), validates time precision with `time_key`,
selects dominant rows from `metadata.polity_priogrid` where `adm0_a3 = code
AND is_dominant`, adds `dominance_score`, cross-joins the time panel and
validates `panel_schema("polity_priogrids", start.precision)`. Columns:
`adm0_a3`, `gid`, `share`, `is_dominant`, `overlap_area_km2`,
`dominance_score` plus the time columns for the panel precision.

### `polity_h3(adm0_a3, resolution, start, end) -> DataFrame`

Validates resolution 0-6 and normalized polity code, validates time precision,
selects dominant rows from `metadata.polity_h3_rXX` for the polity, adds
`dominance_score`, cross-joins the time panel and validates
`panel_schema("polity_h3", start.precision)`. Columns: `adm0_a3`, `h3_index`,
`resolution`, `share`, `is_dominant`, `overlap_area_km2`, `dominance_score`
plus time columns.

### `polity_neighbours(adm0_a3=None, start=None, end=None) -> DataFrame`

Returns neighbour pair rows from `metadata.polity_neighbours`. If `adm0_a3` is
given, filters to pairs where it is either `polity` or `neighbour` after
normalizing the code through `Polity(adm0_a3=...)`; otherwise reads all pairs.
`start` and `end` must be both provided or both omitted (`ValidationError`
otherwise). With both, validates matching precision via `time_key`, cross-joins
the time panel and validates `neighbours_schema(start.precision)`; without
time, validates `neighbours_schema(None)`. Columns: `polity`, `neighbour`,
`shared_border_m`, `shared_border_km`, `source_version`, `source_checksum`, plus
time columns only in panel mode.

## What to avoid

- **Do not call panel methods with mixed or reversed time ranges.** Mixed
  precision fails in `time_key`; reversed range fails in `time_rows`; both
  raise `ValidationError` before returning a frame.
- **Do not pass `include_unassigned=False` when you need the full grid.**
  Default `True` keeps all cells with null assignment fields for unassigned
  ones (`LEFT JOIN`); `False` uses inner `JOIN` and drops them.
- **Do not interpret null `share` as zero dominance in membership-only tables.**
  `dominance_score` is `1.0` when `adm0_a3` exists and `share` is null
  (membership-only r05/r06 or build_h3(overlap=False)); unassigned cells have
  null `adm0_a3` and null `dominance_score`.
- **Do not materialize H3 r06 or full-domain panels on the driver by default.**
  They are lazy Spark DataFrames and can be enormous; filter, aggregate and
  collect bounded results in Spark.
- **Do not bypass the inherited schema validation by adding a DataFrame
  method that skips `self.checked`.** Update `schemas.py`, regenerate docstring
  tables with `python _tools/render_schema_docs.py` (or verify with
  `--check`), and let
  `PanderaSchemaTest.test_dataframe_methods_have_current_schema_tables` catch
  stale docs.
- **Do not call `polity_neighbours(start=...)` with only one time anchor.**
  Both or neither are required.

## Extend or change it

- Add a method as a parameterized Spark SQL query over `self.table(...)` /
  arithmetic `range(...)`, wrap the result with `self.checked(frame,
  panel_schema(...))`, avoid string interpolation of unvalidated values (use
  `_literal` for codes or validated identifiers), and add the schema to
  [retriever schemas](retriever-schemas.md) plus the docstring column table.
- If changing a panel measure, update `_PANEL_MEASURES`/schema docs and SQL
  together; both `polity_*` and full-domain methods use `_DOMINANCE`.
- Regression tests: [`tests/test_metadata_retriever.py`](../../tests/test_metadata_retriever.py)
  covers every method's SQL, full-domain join toggling, time join, code
  filtering/normalization, neighbours filtering/both-anchor requirement,
  resolution rejection, schema validation and stale-doc detection.

Next: inspect exact columns and validation rules in [Retriever schemas](retriever-schemas.md).
