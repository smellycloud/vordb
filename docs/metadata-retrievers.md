# Metadata retrievers: lazy DataFrames and time panels

Use `MetadataRetriever` to read the Iceberg spatial metadata as lazy PySpark
DataFrames, join the full spatial domain to time panels, filter one polity's
dominant cells, and read precomputed neighbour pairs. It needs Spark Connect,
not an ArcadeDB login.

## Where it fits

You are here: **`MetadataRetriever`** → static metadata tables, full-domain
panels, one-polity panels and neighbour panels. See the
[package map](overview.md#package-map) and
[metadata tables](architecture.md#metadata-path-and-iceberg-tables).

```mermaid
flowchart LR
    accTitle: Metadata retrieval path
    accDescr: BaseRetriever provides Spark session, catalog table helpers, time key expansion and schema validation. MetadataRetriever extends BaseRetriever and reads Iceberg metadata tables. Static readers return polities, UN M49, PRIO-GRID, H3 domains and neighbours. Panel methods cross-join the full spatial domain with time keys and attach dominant polity assignments. New source retrievers extend BaseRetriever using the same helpers.
    Stack["Core + Compute stack"] -->|Spark Connect| Base["BaseRetriever: Spark, catalog, time panels, checked"]
    Base -->|inherits| Here["You are here: MetadataRetriever"]
    Here -->|read| Static["Polities, UN M49, domains, neighbours"]
    Here -->|cross join time panel| Panels["Full-domain and one-polity panels"]
    Base -->|helpers| Extend["New source retriever"]
    Static --> Frame["Validated lazy DataFrame"]
    Panels --> Frame
```

## Start Spark

The Core + Compute stack must be running:

```bash
./vordb-setup/start.sh spark
```

`MetadataRetriever()` opens the configured Spark Connect session on first use
and uses the `vordb` catalog from `~/vordb/config.toml`.

```python
from vordb import MetadataRetriever

md = MetadataRetriever()
print(md.catalog, md.table("metadata.polities"))
```

Example output:

```text
vordb vordb.metadata.polities
```

## Static metadata

`md.polities()` returns one row per polity. With the default
`with_neighbours=True`, it also joins the precomputed neighbour table and adds
`neighbours` and `neighbour_count`.

```python
polities = md.polities()
print(polities.count(), [name for name in polities.columns if "neighbour" in name])
print(
    polities.filter("adm0_a3 = 'NOR'")
    .select("adm0_a3", "name", "neighbour_count", "neighbours")
    .collect()
)
```

Example output with the bundled Natural Earth 5.1.1 metadata:

```text
258 ['neighbours', 'neighbour_count']
[Row(adm0_a3='NOR', name='Norway', neighbour_count=3, neighbours=['FIN', 'RUS', 'SWE'])]
```

`md.priogrids()` generates the 259,200 0.5-degree cells arithmetically,
including row, column, centroid and WKT geometry. `md.h3_cells(resolution)`
reads the full H3 domain table for that resolution.

```python
priogrids = md.priogrids()
print(priogrids.count(), priogrids.columns)
print(priogrids.limit(1).collect())

print(md.h3_cells(0).count(), md.h3_cells(0).columns)
```

Example output:

```text
259200 ['gid', 'row', 'col', 'resolution', 'centroid_lat', 'centroid_lon', 'geometry']
[Row(gid=1, row=1, col=1, resolution=Decimal('0.5'), centroid_lat=Decimal('-89.75'), centroid_lon=Decimal('-179.75'), geometry='POLYGON ((-180 -90, -180 -89.5, -179.5 -89.5, -179.5 -90, -180 -90))')]
122 ['h3_index', 'resolution']
```

## Time panels

The panel key is the actual `Time` id for the precision used. There is no
generic `time_id`:

| Precision | Key |
| --- | --- |
| year | `year_id` |
| month | `month_id` |
| week | `week_id` |
| day | `day_id` |

`BaseRetriever.time_key(start, end)` returns that key and rejects mixed
precisions. `BaseRetriever.time_rows(start, end)` returns one row per time step
with every property `Time` derives.

```python
from vordb.retrievers.base import BaseRetriever
from vordb.time import Time

print(BaseRetriever.time_key(Time(year=2024), Time(year=2024)))
print(BaseRetriever.time_rows(Time(year=2024, month=1), Time(year=2024, month=2)))
```

Example output:

```text
year_id
[{'precision': 'month', 'month': 1, 'month_id': 529, 'year_id': 2024}, {'precision': 'month', 'month': 2, 'month_id': 530, 'year_id': 2024}]
```

### Full domain by default

`md.h3_polity_assignments(resolution, start, end)` joins the **full H3
domain** to the dominant polity for every time key. Unassigned cells stay in
the result with `adm0_a3 = null`.

`include_unassigned=False` returns only assigned cells.

```python
year = md.h3_polity_assignments(0, Time(year=2024), Time(year=2024))
print(year.count(), year.columns)
print(
    year.select("h3_index", "resolution", "adm0_a3", "dominance_score", "year_id")
    .limit(5)
    .collect()
)
```

Example output:

```text
122 ['h3_index', 'resolution', 'adm0_a3', 'share', 'is_dominant', 'overlap_area_km2', 'dominance_score', 'precision', 'year_id']
[Row(h3_index=576495936675512319, resolution=0, adm0_a3='RUS', dominance_score=0.0484240058560504, year_id=2024), Row(h3_index=576531121047601151, resolution=0, adm0_a3=None, dominance_score=None, year_id=2024), Row(h3_index=576566305419689983, resolution=0, adm0_a3=None, dominance_score=None, year_id=2024), Row(h3_index=576601489791778815, resolution=0, adm0_a3='GRL', dominance_score=0.41524408064402274, year_id=2024), Row(h3_index=576636674163867647, resolution=0, adm0_a3='SWE', dominance_score=0.1614026439709086, year_id=2024)]
```

The same method works at month, week and day precision. The key column changes
with the `Time` precision; the other derived ids stay alongside it.

```python
monthly = md.h3_polity_assignments(0, Time(year=2024, month=1), Time(year=2024, month=2))
print([monthly.select("month_id").distinct().orderBy("month_id").collect(), monthly.columns])

daily = md.h3_polity_assignments(
    0,
    Time(year=2024, month=1, day=1),
    Time(year=2024, month=1, day=2),
)
print([daily.select("day_id").distinct().orderBy("day_id").collect(), daily.columns])
```

Example output:

```text
[[Row(month_id=529), Row(month_id=530)], ['h3_index', 'resolution', 'adm0_a3', 'share', 'is_dominant', 'overlap_area_km2', 'dominance_score', 'month', 'month_id', 'precision', 'year_id']]
[[Row(day_id=16072), Row(day_id=16073)], ['h3_index', 'resolution', 'adm0_a3', 'share', 'is_dominant', 'overlap_area_km2', 'dominance_score', 'day', 'day_id', 'iso_week', 'iso_week_year', 'month', 'month_id', 'precision', 'week_id', 'year_id']]
```

### PRIO-GRID panels and dominance

`md.priogrid_polity_assignments(start, end)` is the same full-domain panel for
PRIO-GRID. Only `is_dominant` rows are attached. `dominance_score` is the
dominant polity's `share`; it is `1.0` for r05/r06 membership rows where
`share` is null, and null for unassigned cells.

```python
pg_year = md.priogrid_polity_assignments(Time(year=2024), Time(year=2024))
print(pg_year.count(), pg_year.filter("adm0_a3 IS NULL").count())
print(md.priogrid_polity_assignments(Time(year=2024), Time(year=2024)).limit(5).collect())
print(
    pg_year.filter("gid = 116139")
    .select("gid", "adm0_a3", "share", "dominance_score", "year_id")
    .collect()
)
```

Example output starts with:

```text
259200 164470
```

The cell for gid 116139 carries `adm0_a3='BRA'`, `share=0.9766291371160233`,
and `dominance_score=0.9766291371160233`.

Large H3 panels are real jobs. H3 r06 monthly for one year is about 169M rows;
an H3 r06 panel from 1980 to 2026 is about 8 billion rows. Keep panels lazy,
filter before collecting, and prefer `include_unassigned=False` when unassigned
cells are irrelevant. Define the frame without triggering an action:

```python
big_df = md.h3_polity_assignments(
    resolution=6, start=Time(year=1980, month=1), end=Time(year=2026, month=12)
)
print(big_df.columns)
```

Do not call `.count()` or `.tail()` on that frame casually; it is a lazy
full-domain job.

### One polity over time

`polity_priogrids` and `polity_h3` filter to one polity. They return only that
polity's dominant cells, then repeat them across the requested time keys.

```python
print(md.polity_priogrids("NOR", Time(year=2024), Time(year=2024)).count())
norway_h3 = md.polity_h3("NOR", 0, Time(year=2024), Time(year=2024))
print(norway_h3.columns)
```

Example output:

```text
555
['adm0_a3', 'h3_index', 'resolution', 'share', 'is_dominant', 'overlap_area_km2', 'dominance_score', 'precision', 'year_id']
```

## Polity neighbours

`metadata.polity_neighbours` is built by `vordb metadata build polities`;
`graph ingest polities` also writes the aggregated list onto the `Polity`
vertex. `md.polity_neighbours()` just reads the table.

```python
print(md.polity_neighbours("PAK").orderBy("shared_border_km", ascending=False).limit(3).collect())
print(md.polity_neighbours("NOR", Time(year=2024), Time(year=2024)).count())
```

Example output starts with the India–Pakistan border row and ends with the
three Norway neighbour panel rows:

```text
[Row(polity='IND', neighbour='PAK', shared_border_m=2657135.450515469, shared_border_km=2657.135450515469, source_version='5.1.1', source_checksum='ce1ac7036499a0edd641fbc093cd209a98f96a49d2eca8480aaacad35138a7f6'), ...]
3
```

## `BaseRetriever`

`BaseRetriever` contains only what every source needs:

- a lazy Spark session;
- the Iceberg catalog and `table()` / `read()` / `sql()`;
- `time_key`, `time_rows`, `time_panel` and `with_time`.

It knows nothing about polities, PRIO-GRID or H3.

A new source subclasses it:

```python
from typing import Any

from vordb.retrievers.base import BaseRetriever
from vordb.time import Time


class DemoRetriever(BaseRetriever):
    """A tiny source retriever used to show the extension points."""

    def rows(self) -> Any:
        """Return one demo row."""
        return self.sql("SELECT 1 AS id, 'demo' AS label")

    def panel(self, start: Time, end: Time) -> Any:
        """Return the demo rows across the requested time keys."""
        return self.with_time(self.rows(), start, end)


demo = DemoRetriever(md.spark)
print(demo.panel(Time(year=2024), Time(year=2024)).collect())
```

Example output:

```text
[Row(id=1, label='demo', precision='year', year_id=2024)]
```

For a real source such as UCDP or FIRMS:

1. publish its tables under an Iceberg namespace;
2. subclass `BaseRetriever`;
3. read with `self.read("ucdp.events")` or `self.table("...")`;
4. keep source filters and joins in the subclass;
5. use `self.with_time(frame, start, end)` when the source needs a time panel;
6. keep the Spark/time plumbing in the base.

A skeleton:

```python
from typing import Any

from vordb import BaseRetriever, Time


class UcdpRetriever(BaseRetriever):
    """A minimal source retriever over an Iceberg table."""

    def events(self) -> Any:
        """Return raw source rows."""
        return self.read("ucdp.events")

    def events_panel(self, start: Time, end: Time) -> Any:
        """Repeat raw rows across the time keys in the range."""
        return self.with_time(self.events(), start, end)
```

## Cleanup

Stop the Spark session when you are done:

```python
md.spark.stop()
print("Metadata retriever walkthrough complete.")
```

## Next

- [Retriever base reference](reference/retrievers-base.md) for `BaseRetriever`
  contracts and time validation.
- [Metadata retriever reference](reference/metadata-retriever.md) for every
  method and its schema.
- [Getting started walkthrough](getting-started.md) for connection, records and
  metadata setup.
