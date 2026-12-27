# `vordb.metadata.index`: lazy polity lookup and cell membership

`MetadataIndex` resolves a polity identifier or name against the Iceberg
metadata tables and pages polity-to-cell membership without materializing a
large country's full cell set on the driver. `default_index()` opens one
process-wide index on first use; `Polity` and cell objects call it through the
`SpatialLookup` protocol.

## Where it fits

You are here: ISO/name/M49 for a polity or a cell key → **Spark SQL lookups and
paged iterators** → `Polity`, `Priogrid`, `H3` objects and `MetadataRetriever`
panel helpers. See the [package overview](../overview.md#where-it-fits) and
[metadata tables](../architecture.md#metadata-path-and-iceberg-tables).

Callers: `space.Polity` constructors (when not given `adm0_a3`),
`Polity.priogrids`, `Polity.h3`, `Priogrid.polity`, `H3.polity`,
`Vordb.index`, and user code. Tests:
[`tests/test_metadata_index.py`](../../tests/test_metadata_index.py) and
[`tests/test_space.py`](../../tests/test_space.py) (injected lookup).

## Try it

Offline with a scripted Spark double; no Spark Connect required:

```python
from vordb.metadata.index import MetadataIndex


class FakeFrame:
    def __init__(self, rows):
        self._rows = rows

    def collect(self):
        return self._rows


class FakeSpark:
    def __init__(self):
        self.statement = ""

    def sql(self, statement):
        self.statement = statement
        return FakeFrame(
            [
                {
                    "adm0_a3": "NOR",
                    "name": "Norway",
                    "iso_a2": "NO",
                    "iso_a3": "NOR",
                    "iso_a2_eh": "NO",
                    "iso_a3_eh": "NOR",
                    "un_a3": "578",
                    "m49_code": "578",
                    "type": "Sovereign country",
                }
            ]
        )


spark = FakeSpark()
index = MetadataIndex(spark, catalog="vordb")
norway = index.polity(iso_a3="NOR")
print(norway.adm0_a3, norway.name, norway.un_m49)
print("m.iso_a3" in spark.statement, "p.iso_a3_eh" in spark.statement)
```

Expected output:

```text
NOR Norway 578
True True
```

Live use needs Spark Connect and built metadata tables:
`MetadataIndex.connect()` opens the configured session and catalog, or
`Vordb.connect().index` returns the cached process-wide index. For example
`Polity(iso_a3="NOR").priogrids` calls `priogrids_for("NOR")` and yields
`Priogrid` objects one page at a time.

## Contract

### `MetadataIndex(spark, *, catalog="vordb", page_size=50_000)`

Constructor rejects empty `catalog` or non-positive `page_size` with
`ValidationError`. Stores the Spark session (duck-typed `SparkLike`), catalog
name, page size and an in-memory `_polity_cache` of `Polity` by `adm0_a3`.

- `connect() -> MetadataIndex` (classmethod): imports `metadata.commands`,
  opens `spark_session()` and constructs with `catalog=Settings.load().catalog`.
  Raises `ValidationError` if pyspark is absent (from `spark_session`).
- `resolve_polity(*, adm0_a3=None, iso_a2=None, iso_a3=None, un_m49=None,
  name=None) -> dict[str, Any]`: requires at least one identifier
  (`ValidationError`). Validates identifiers using the same space helpers:
  `adm0_a3` uppercase 3-letter, `iso_a2` 2-letter, `iso_a3` 3-letter,
  `un_m49` digits zero-padded to 3; invalid codes raise `ValidationError`
  before any query. Builds SQL over `metadata.polities p` left-joined to
  `metadata.un_m49 m` on `m.iso_a3 = CASE WHEN p.iso_a3_eh IN ('-99','-099','')
  OR p.iso_a3_eh IS NULL THEN p.iso_a3 ELSE p.iso_a3_eh END`, with bound-like
  escaped literals. Conditions: `p.adm0_a3`, ISO-2/ISO-3 match either `_eh` or
  strict column, `m.m49_code`, and case-insensitive `lower(p.name)`. Selects
  polity columns plus `m49_code` as `p.un_a3` unless invalid/empty, then
  `m.m49_code`. No rows raises `ValidationError` listing identifiers. Multiple
  rows: if exactly one has `type` in `{"Sovereign country", "Country"}` it
  wins; otherwise raises `ValidationError("Ambiguous polity; matches ...")`
  with sorted `adm0_a3 (type)` entries. Returns the matching row dict.
- `polity(...) -> Polity`: calls `resolve_polity` with the same keyword
  identifiers and converts the row via `_polity_from_row` to a `Polity` with
  normalized identifiers, extra columns in `metadata`, and `lookup=self`.
  `name` resolved from the row is used when caller did not pass a name; ISO
  codes prefer `_eh` values then strict; M49 prefers `m49_code`/`un_a3`.
- `priogrids_for(adm0_a3) -> Iterator[Priogrid]`: validates code; pages
  `SELECT gid FROM metadata.polity_priogrid WHERE adm0_a3 = ... AND gid > last
  ORDER BY gid LIMIT page_size`, yielding `Priogrid(gid, lookup=self)` and
  setting `last = int(value)`. Stops when a page is shorter than `page_size`.
  Includes every assigned (including shared border) cell, not only dominant
  cells.
- `h3_for(adm0_a3, resolution) -> Iterator[H3]`: validates code and resolution
  (through `polity_h3`: `ValidationError` outside 0-6 before querying); pages
  the same way over `metadata.polity_h3_rXX` ordered by `h3_index` with `>`
  cursor and yields `H3(index, lookup=self)`.
- `priogrid_polity(gid) -> Polity | None`: validates `Priogrid(gid)`; queries
  `metadata.polity_priogrid` where `gid = ... AND is_dominant AND adm0_a3 IS
  NOT NULL ORDER BY share DESC LIMIT 1`; returns cached/looked-up `Polity` or
  `None`.
- `h3_polity(index) -> Polity | None`: validates `H3(index)` to get resolution;
  queries `metadata.polity_h3_rXX` for dominant row ordered by `share DESC
  LIMIT 1`; returns cached `Polity` (`_polity_by_code` caches `self.polity(
  adm0_a3=...)`) or `None`.

`default_index() -> MetadataIndex` returns `_open_default_index()`, a
`lru_cache(maxsize=1)` instance opened with `MetadataIndex.connect()`. Tests
inject a lookup directly into space objects or reset the default cache when
needed.

## What to avoid

- **Do not confuse `priogrids_for`/`h3_for` with dominant membership.**
  Forward polity→cells returns every assigned cell including border cells shared
  with another polity; reverse `priogrid_polity`/`h3_polity` returns the
  dominant polity of one cell (ordered by share).
- **Do not iterate a large polity's `h3_for` into a Python list.** The methods
  page by `50,000` rows specifically so large countries do not materialize on
  the driver; consume pages/aggregate in Spark or stream.
- **Do not pass sentinel `-99` or malformed codes.** Validation runs before
  querying and raises `ValidationError`; for Natural Earth ambiguous codes
  `iso_a3` matches `_eh` first and sovereign/country rows win over dependencies
  only when exactly one preferred row exists.
- **Do not edit `metadata.un_m49` behavior in ad hoc joins.** The M49 join here
  is the supported lookup: prefer a valid Natural Earth `un_a3`, otherwise fill
  from `metadata.un_m49.m49_code`; Norway is the documented gap.
- **Do not create a new `MetadataIndex` per cell.** Use `default_index()` or
  pass the index into space objects; `_polity_cache` avoids repeated Spark
  lookups for dominant polity results.

## Extend or change it

- Add a lookup identifier by extending `resolve_polity` validation/SQL,
  `SpatialLookup`/`Polity` keyword arguments and tests in
  [`tests/test_metadata_index.py`](../../tests/test_metadata_index.py) and
  [`tests/test_space.py`](../../tests/test_space.py).
- If changing paging, keep strict `>` keyset pagination (`gid`/`h3_index`) and
  test pages at exactly `page_size` in
  [`tests/test_metadata_index.py`](../../tests/test_metadata_index.py).
- Regression tests: `PolityLookupTest` covers ISO/name/M49 matching, invalid
  codes, no identifier, missing/ambiguous matches and sovereign preference;
  `CellPaginationTest` covers page cursors and resolution rejection;
  `CellPolityTest` covers dominant lookup and unassigned cells.

Next: query metadata DataFrames through [MetadataRetriever](metadata-retriever.md)
or see the table definitions in [Metadata build](metadata-build.md).
