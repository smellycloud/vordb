# `vordb.metadata.commands`: operations behind `vordb metadata`

Each function here is one command surface: download a source, upload an
artifact to RustFS, open the configured Spark Connect session, or build one
metadata table. The CLI delegates to these functions; scripts can call them
directly.

## Where it fits

You are here: `vordb metadata ...` command → **`commands` functions** →
source download, `Uploader`, Spark Connect `MetadataBuilder` → Iceberg. See the
[package overview](../overview.md#where-it-fits) and
[Metadata build](metadata-build.md) for SQL details.

Callers: `vordb.cli._run_metadata` and `_run_metadata_build`; tests patch these
functions. Tests:
[`tests/test_metadata_commands.py`](../../tests/test_metadata_commands.py) and
[`tests/test_cli.py`](../../tests/test_cli.py#L80).

## Try it

Offline parsing example:

```python
from vordb.metadata.commands import parse_resolutions

print(parse_resolutions("3, 0..2, 6"))
print(parse_resolutions("6,3,3"))
try:
    parse_resolutions("7")
except Exception as exc:
    print(type(exc).__name__, exc)
```

Expected output:

```text
[0, 1, 2, 3, 6]
[3, 6]
ValidationError Resolution must be 0-6, got 7
```

Live command examples require Spark Connect, ArcadeDB where noted, and
network access for downloads:

```text
vordb metadata download
vordb metadata upload ~/vordb/naturalearth/ne_10m_admin_0_countries \
  --key naturalearth/ne_10m_admin_0_countries
vordb metadata build polities \
  --manifest ~/vordb/naturalearth/provenance.json \
  --source s3a://vordb/naturalearth/ne_10m_admin_0_countries/ne_10m_admin_0_countries.shp
vordb metadata download-m49
vordb metadata build m49
vordb metadata build priogrid
vordb metadata build h3 --resolution 3
```

`download` stores outputs under `DEFAULT_SOURCE_DIR` /
`DEFAULT_M49_DIR` (`~/vordb/naturalearth`, `~/vordb/un_m49`). `build polities`
needs `--manifest` (a `provenance.json`) and an optional `--source` path as the
Spark server sees it; `build h3` defaults to `0..6` via the CLI.

## Contract

Constants: `DEFAULT_SOURCE_DIR = HOME_DIR / "naturalearth"`, `DEFAULT_M49_DIR =
HOME_DIR / "un_m49"`.

### `download(target: Path | None = None) -> Download`

Runs `NaturalEarthSource().download(target or DEFAULT_SOURCE_DIR)`. Returns
the verified `Download`; raises `ValidationError` on extraction/shapefile/
version problems and propagates storage errors.

### `download_m49(target: Path | None = None) -> UnM49Download`

Fetches, parses and records the UN M49 overview under `target or
DEFAULT_M49_DIR`. Returns `UnM49Download`; raises `ValidationError` when the
table is missing/short/malformed/duplicate.

### `upload(path: Path, key: str, uploader: Uploader | None = None) -> list[str]`

Uses `uploader or Uploader.from_settings()`. If `path` is a directory, calls
`upload_tree(path, key)`; otherwise uploads one file under `key` and returns a
one-element list of `s3a://` URIs. Raises `ValidationError` for invalid
keys/missing files/empty directories.

### `spark_session(url: str | None = None) -> SparkLike`

Loads `Settings.load()`, imports `pyspark.sql` lazily (missing dependency raises
`ValidationError("pyspark is not installed; install vordb[spark]")`), builds
`SparkSession.builder.remote(url or settings.spark_connect)` with
`spark.sedona.join.autoBroadcastJoinThreshold=-1`, and returns
`getOrCreate()`. The broadcast pin is required on Spark 4.1.4 with Sedona 1.9.1
because the broadcast spatial index fails with `IllegalAccessError` in
`IndexSerde`.

### `build_polities(manifest, *, source=None, catalog=None, spark=None) -> list[BuildResult]`

Loads `Download.load(manifest)`, opens `spark or spark_session()` with
`catalog or Settings.load().catalog`, and calls
`MetadataBuilder(...).build_polities(download, source=source)`. Returns
`polities` and `polity_neighbours` results. Missing/incomplete manifest raises
`ValidationError`.

### `build_priogrid(*, catalog=None, spark=None) -> BuildResult`

Builds and publishes `metadata.polity_priogrid` through
`MetadataBuilder.build_priogrid()`. Uses Spark or configured session.

### `build_m49(manifest=None, *, catalog=None, spark=None) -> BuildResult`

Loads `manifest` or `DEFAULT_M49_DIR / "provenance.json"` with
`unm49.load`, then calls `MetadataBuilder.build_un_m49(record.rows)`. Returns
the `metadata.un_m49` result.

### `build_h3(resolutions, *, catalog=None, spark=None) -> list[BuildResult]`

Accepts an iterable of resolutions. If any requested level is below
`DERIVED_BASE_RESOLUTION` (3), adds 3 to the levels to build and orders 3 first
(other levels ascending). For each level calls
`builder.build_h3_domain(resolution)` then `builder.build_h3(resolution)`.
Returns results in the caller's requested order (not the dependency-build
order). Out-of-range levels raise `ValidationError` from the builder/table
helper. Coarse requested tables rely on r03 overlap rows built in the same
call; r03 domain/table are built even if not requested.

### `parse_resolutions(value: str) -> list[int]`

Parses comma-separated single levels (`3`), inclusive ranges (`0..6`) and
mixtures (`0,2,6`) into ascending unique integers. Empty parts, non-integers or
levels outside `0..6` raise `ValidationError`. Used by the CLI's
`--resolution` defaults (`0..6`).

## What to avoid

- **Do not call `build_h3([0, 1, 2])` expecting only three table builds and no
  r03.** r03 is built first as the overlap source; the return list contains
  only requested levels, but `metadata.polity_h3_r03` and its domain table are
  also built and published. Budget time accordingly.
- **Do not rely on a local shapefile path with remote Spark Connect.** Pass
  `--source s3a://...` (after `vordb metadata upload`) because the Spark server
  resolves paths in its own filesystem namespace; the builder itself does not
  upload.
- **Do not call `spark_session()` in offline tests or without the `spark`
  extra.** pyspark is optional at import time; the function raises
  `ValidationError` when missing. Inject a fake `spark` into `build_*` in
  tests.
- **Do not expect `build h3` to build membership-only tables.** The command
  calls `build_h3(resolution)` with default `overlap=True`; only direct
  `MetadataBuilder.build_h3(..., overlap=False)` is the membership escape
  hatch.
- **Do not add another Spark session builder elsewhere.** Keep the Sedona
  broadcast pin in this function a single place; bypassing it reintroduces the
  `IllegalAccessError`.

## Extend or change it

- Add a new metadata command by adding a `MetadataBuilder` method, a thin
  function here with optional `catalog`/`spark` injection, a CLI subparser in
  `vordb.cli._build_parser` and dispatch in `_run_metadata_build`, then tests in
  [`tests/test_metadata_commands.py`](../../tests/test_metadata_commands.py)
  and [`tests/test_cli.py`](../../tests/test_cli.py).
- Keep `parse_resolutions` the only parser for `--resolution`; ranges and
  ordering tests live in `ResolutionTest`.
- Regression tests: [`tests/test_metadata_commands.py`](../../tests/test_metadata_commands.py)
  covers resolution forms/rejections, default targets, manifest loading,
  uploader delegation, builder calls and h3 ordering; CLI tests cover printed
  table names and required manifest errors.

Next: see [Metadata upload](metadata-upload.md) for artifact transfer or
[Metadata build](metadata-build.md) for SQL.
