# `vordb.metadata.tables`: Iceberg table names and SQL identifier checks

This module is the single naming authority for the `metadata` Iceberg
namespace. It builds per-resolution H3 table names, staging table names and
catalog-qualified Spark table references, validating every identifier segment
so configuration cannot inject SQL.

## Where it fits

You are here: metadata build/index/retriever/caller → **table name helpers** →
Spark SQL against Iceberg. See the
[package overview](../overview.md#where-it-fits) and the
[Iceberg table list](../architecture.md#metadata-path-and-iceberg-tables).

Callers: `metadata.build`, `metadata.index`, `metadata.commands`,
`graph.ingest` and `retrievers.base`/`retrievers.metadata`. Tests:
[`tests/test_metadata.py`](../../tests/test_metadata.py#L117).

## Try it

```python
from vordb.metadata.tables import build_table, h3_cells, polity_h3, qualified

print(h3_cells(6))
print(polity_h3(0))
print(build_table("metadata.polities"))
print(qualified("metadata.polities", "vordb"))
try:
    qualified("metadata.polities", "bad catalog")
except Exception as exc:
    print(type(exc).__name__, exc)
```

Expected output:

```text
metadata.h3_cells_r06
metadata.polity_h3_r00
metadata.polities__build
vordb.metadata.polities
ValidationError Not a SQL identifier: 'bad catalog'
```

## Contract

Constants:

- `NAMESPACE = "metadata"`.
- `POLITIES = "metadata.polities"`, `POLITY_PRIOGRID =
  "metadata.polity_priogrid"`, `POLITY_NEIGHBOURS =
  "metadata.polity_neighbours"`, `UN_M49 = "metadata.un_m49"`, `BUILDS =
  "metadata.builds"`.

### `h3_cells(resolution: int) -> str`

Returns `metadata.h3_cells_r{resolution:02d}` for resolution `0..6`. Raises
`ValidationError` outside that range.

### `polity_h3(resolution: int) -> str`

Returns `metadata.polity_h3_r{resolution:02d}` for resolution `0..6`. Raises
`ValidationError` outside that range.

### `build_table(table: str) -> str`

Returns the staging sibling `<table>__build` (for example
`metadata.polities__build`). It does not validate the input itself; builders
pass constants or qualified names.

### `qualified(table: str, catalog: str) -> str`

Returns `f"{catalog}.{table}"` after splitting both on `.` and checking every
segment against `^[A-Za-z_][A-Za-z0-9_]*$`. Empty, whitespace, punctuation or
hyphenated segments raise `ValidationError("Not a SQL identifier: ...")`.
This validation is why SQL strings in `build.py`, `index.py` and `retrievers`
can safely interpolate table names from configuration. Catalog names may be
multi-part (for example `spark_catalog`); tables are normally
`metadata.<name>`. Spark uses this qualified form for reads/writes, while
`build.publish` deliberately renames to an **unqualified** destination.

### Package exports on `vordb.metadata`

`vordb.metadata.__all__` re-exports the table-name constants and helpers from
this module (`BUILDS`, `POLITIES`, `POLITY_NEIGHBOURS`, `POLITY_PRIOGRID`,
`UN_M49`, `build_table`, `h3_cells`, `polity_h3`, `qualified`), plus
`MetadataIndex`/`default_index` from `metadata.index`, `Download`/
`NaturalEarthSource`/`checksum` from `metadata.naturalearth`,
`UnM49Download` and `COLUMNS` as `M49_COLUMNS` from `metadata.unm49`, and
`MetadataRetriever`. `MetadataRetriever` is resolved lazily by
`vordb.metadata.__getattr__` to avoid an import cycle with `vordb.__init__`;
importing any other missing attribute raises `AttributeError`.

## What to avoid

- **Do not interpolate catalog or table names into SQL without `qualified()`.**
  It is the identifier trust boundary; bypassing it allows invalid or injected
  SQL.
- **Do not use `build_table()` output as a published table name.** Staging
  names end in `__build`; only `publish` renames them into place after checking
  rows.
- **Do not assume a parent H3 table exists.** Each resolution has its own
  `h3_cells_rNN` and `polity_h3_rNN`; there is no parent table.
- **Do not pass resolutions as strings to these helpers.** They compare
  integers and format two digits; the CLI parses text with
  `metadata.commands.parse_resolutions` first.
- **Do not edit a constant by hand in one module.** `build.py`, `index.py` and
  `graph/ingest.py` import these names; change them here and run the tests.

## Extend or change it

- Add a new table constant here and export it from `vordb.metadata.__init__`
  if callers should see it; add a name test in
  [`tests/test_metadata.py`](../../tests/test_metadata.py).
- Keep `qualified()` validation strict when adding catalog features; add a
  test for a valid dotted catalog and a rejected identifier.
- Regression tests: [`tests/test_metadata.py`](../../tests/test_metadata.py)
  checks namespace, per-resolution H3 names, range validation, staging sibling,
  catalog qualification and rejected identifiers.

Next: see how staging names are published in [Metadata build](metadata-build.md).
