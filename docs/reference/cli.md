# `vordb.cli` and `vordb.__main__`: the `vordb` command line

The `vordb` executable (`vordb.cli:main`) manages non-secret settings,
credentials, graph schema, spatial graph ingest and metadata builds. It prints
human-readable summaries or a concise error (`vordb: <message>`) with exit
status 1 for `VordbError`; `python -m vordb` runs the same entry point via
`vordb.__main__`.

## Where it fits

You are here: shell operator → **`vordb` CLI** → `Settings`/`auth`, `Vordb`,
`GraphIngester`, `metadata.commands`. See the
[package overview](../overview.md#where-it-fits) and the
[contributor guide](../guide-contributing.md) for adding commands.

Callers: users in a terminal (`vordb config`, `vordb login`, `vordb graph
ingest`, `vordb metadata build`, ...); tests call `main([...])` with temporary
config/netrc paths patched. Tests:
[`tests/test_cli.py`](../../tests/test_cli.py), plus command-level tests in
[`tests/test_metadata_commands.py`](../../tests/test_metadata_commands.py) and
[`tests/test_graph_ingest.py`](../../tests/test_graph_ingest.py).

## Try it

Offline:

```python
from vordb.cli import main

main(["version"])
```

Expected output:

```text
vordb 0.1.0
```

`main` accepts `argv: Sequence[str] | None = None`; `None` parses
`sys.argv[1:]`. `argparse` errors (unknown command/option, missing required
positional) exit 2 with usage; `VordbError` (validation, auth, connection)
writes `vordb: <message>` to stderr and raises `SystemExit(1)`.

## Contract

### `main(argv: Sequence[str] | None = None) -> None`

Builds the parser, parses arguments and dispatches. Any `VordbError` is caught
at this boundary, printed as `vordb: <message>` to stderr and converted to
`SystemExit(1)`. Non-`VordbError` exceptions (for example `OSError` or
unexpected Spark failures) propagate with traceback for debugging. Successful
commands print to stdout; credential values are never printed.

### `vordb.__main__`

Module runnable with `python -m vordb`; calls `vordb.cli.main()` when executed
as `__main__`.

### Commands

| Command | Effect | Side effects |
| --- | --- | --- |
| `vordb version` | Print `vordb <__version__>` (`0.1.0`) | None |
| `vordb config` | Print effective settings and `Settings.default_path()` | Reads `~/vordb/config.toml` (creates defaults if missing via `Settings.load()`) |
| `vordb url VALUE`, `database VALUE`, `spark VALUE`, `catalog VALUE`, `s3 VALUE`, `bucket VALUE` | Set one setting and save atomically | Writes `~/vordb/config.toml` mode `0600`; prints `<field> = <value>`. Field mapping: `spark`→`spark_connect`, `s3`→`s3_endpoint` |
| `vordb login EMAIL [--host host:port]` | Store one login/password in netrc for configured ArcadeDB URL and S3 endpoint, or only `--host`; prompts for password | Writes `~/.netrc` mode `0600`; prints `credentials stored for <hosts>` |
| `vordb schema ensure` | Open configured ArcadeDB session and call `Vordb.ensure_schema()` | Runs idempotent DDL; prints `<count> schema statements applied`; needs `updateSchema` rights |
| `vordb graph ingest {polities,priogrid,h3,all}` | Open configured session with timeout 3600, ensure schema, open Spark session, run `GraphIngester` methods; `--resolution` accepts `3`, `0..6`, `0,2,6` (default `0..6`); `--batch-size` and `--edge-batch-size` default 20,000; `--edges-only` is valid only with `h3` | Writes/merges graph spatial vertices and replaces dominant edges; prints `Polity`, `Priogrid`, `H3 rNN`, `Polity-Priogrid`, `Polity-H3 rNN` counts; closes Spark in `finally` |
| `vordb metadata download [--target DIR]` | Download, checksum and unpack Natural Earth into `DIR` or `~/vordb/naturalearth` | Writes archive, extracted shapefile and `provenance.json`; prints `<shapefile> (<checksum[:16]>…)` |
| `vordb metadata download-m49 [--target DIR]` | Download and parse UN M49 overview into `DIR` or `~/vordb/un_m49` | Writes HTML, `un_m49.json` and `provenance.json`; prints `<rows_file> (<n> rows, <checksum[:16]>…)` |
| `vordb metadata upload PATH --key KEY` | Upload one file or directory tree to configured RustFS bucket | Writes objects to S3; prints each `s3a://...` URI |
| `vordb metadata build polities --manifest PATH [--source PATH]` | Build `metadata.polities` and `metadata.polity_neighbours` via Spark | `--manifest` required (`ValidationError` otherwise); optional `--source` is path as Spark sees it; publishes Iceberg tables and build record; prints each table/rows/run id prefix |
| `vordb metadata build priogrid` | Build `metadata.polity_priogrid` | Publishes Iceberg table and build record |
| `vordb metadata build m49 [--manifest PATH]` | Build `metadata.un_m49` from manifest or default `~/vordb/un_m49/provenance.json` | Publishes Iceberg table and build record |
| `vordb metadata build h3 [--resolution LIST]` | Build `metadata.h3_cells_rXX` and `metadata.polity_h3_rXX` for `LIST` (default `0..6`; coarse levels add r03 dependency) | Publishes Iceberg tables and build records; prints only requested results |

### Helpers used by dispatch

- `_FIELD_BY_COMMAND` and `_SETTING_HELP` map the six setter commands to
  `Settings` fields and help text.
- `_run_graph` validates `--edges-only` only with `h3`, parses resolutions with
  `metadata.commands.parse_resolutions`, opens one Spark session, constructs
  `GraphIngester` with `Settings.load().catalog` and batch sizes, dispatches by
  kind, closes Spark in `finally`, and prints counts.
- `_run_metadata` dispatches download/download-m49/upload; `_run_metadata_build`
  requires `--manifest` for polities, accepts optional for `m49`, no manifest
  for priogrid/h3; `_write_settings` prints comment with
  `Settings.default_path()` then all six settings.

Configuration and credentials are documented in [Config](config.md) and
[Auth](auth.md); metadata assembly in [Metadata commands](metadata-commands.md);
graph spatial ingest in [Graph ingest](graph-ingest.md).

## What to avoid

- **Do not use CLI setters for secrets.** `vordb login` writes only to
  `~/.netrc`; settings stay non-secret in `config.toml`.
- **Do not run `vordb metadata build polities` without `--manifest`.** Dispatch
  raises `ValidationError` and exits 1; create the manifest via `vordb metadata
  download` first.
- **Do not pass `--edges-only` with `polities` or `priogrid`.** It raises
  `ValidationError("--edges-only is only valid with h3")`.
- **Do not run `vordb graph ingest all` or high-resolution H3 without planning
  memory/time.** `all` includes full H3 0-6 (about 16.5M cells, multi-GB) and
  rebuilds edges; the stack docs and [Graph ingest](graph-ingest.md) describe
  memory limits and bucket sizes.
- **Do not forget to close a Spark session in a new command.** `_run_graph`
  closes it in `finally`; follow the same pattern so a failed command does not
  leak a remote session.

## Extend or change it

- Add a subcommand in `_build_parser`, validate input in dispatch or the called
  function (`VordbError` for clean exit), implement the operation in a module
  function/method rather than inside `cli.py`, print one concise summary, and
  add tests in [`tests/test_cli.py`](../../tests/test_cli.py) that patch config/
  netrc paths and mock network calls.
- Keep `main` a thin dispatcher; put reusable logic in `runtime`,
  `metadata.commands`, `graph.ingest` or `auth` so scripts can call it.
- Regression tests: [`tests/test_cli.py`](../../tests/test_cli.py) covers
  version/config persistence/login/schema ensure, metadata download/build
  summaries, graph ingest counts/hints/edges-only/resolution parsing, required
  manifest, unknown commands, invalid config and clean credential errors.

Next: read the [Contributor guide](../guide-contributing.md) for extension
points and checks, or return to the [package overview](../overview.md).
