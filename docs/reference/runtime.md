# `vordb.runtime`: one entry point for schema, writes and reads

`Vordb` binds a schema manager, `GraphWriter`, `GraphReader` and ArcadeDB
client to one configured database. `Vordb.connect()` resolves settings from
`~/vordb/config.toml` and credentials from `~/.netrc`; it is the normal entry
point for scripts and CLIs. `ContextClosable` supplies `with` support for
owned connections.

## Where it fits

You are here: caller session → **`Vordb.connect()` / `Vordb`** → schema ensure,
`save`, `query`, `reader`, `writer`, `index`. See the
[package overview](../overview.md#where-it-fits); write details are in
[Graph writes](graph-writes.md).

Callers: `vordb.cli` (`schema ensure`, `graph ingest`), `vordb-io` extractors
and retrievers, the [getting started walkthrough](../getting-started.md). Tests:
[`tests/test_runtime.py`](../../tests/test_runtime.py) and
[`tests/test_cli.py`](../../tests/test_cli.py).

## Try it

Requires the local ArcadeDB service and credentials stored with
`vordb login you@example.org`. Run from `vordb/` with the package importable.

```python
from vordb import Vordb

with Vordb.connect(timeout=10) as runtime:
    print(runtime.query("RETURN 1 AS value").rows)
```

Expected output:

```text
({'value': 1},)
```

`Vordb.connect()` uses `Settings.load().url` and `database` (defaults
`http://127.0.0.1:2480`, `vordb`), looks up `credentials` for the URL's
`host:port`, and builds an `ArcadeDBClient`. The `with` block closes the
runtime, which calls the client's `close()` if present.

## Contract

### `Vordb(client)`

Constructed directly with any `GraphExecutor` (used by tests), or via
`Vordb.connect()`. State: `reader` (`GraphReader`), `writer` (`GraphWriter`),
and the private client reused by schema, query and `index` callers.

| Member | Contract |
| --- | --- |
| `Vordb.connect(*, url=None, database=None, timeout=30.0) -> Vordb` | Loads `Settings.load()`, overrides `url`/`database` when given, loads `(login, password)` for `host_from_url(endpoint)` and constructs `ArcadeDBClient`. Raises `AuthenticationError` when no usable credential exists; `ConnectionError`/HTTP errors occur when statements are sent |
| `connect(*, url=None, database=None, timeout=30.0) -> Vordb` | Module-level shortcut for `Vordb.connect` |
| `ensure_schema() -> int` | Calls `SchemaManager(self._client).ensure()` and returns how many schema statements changed the schema |
| `client` property | Returns the `GraphExecutor` for advanced statements; callers can pass it to `GraphIngester`, `AssetWriter` or retriever helpers |
| `index` property | Returns the process-wide `MetadataIndex` via `metadata.index.default_index()`; first access may start Spark Connect |
| `save(record: Data) -> str` | Delegates to `GraphWriter.save`; returns `"inserted"`, `"updated"` or `"skipped"`; changes the graph and links space |
| `save_many(records) -> IngestReport` | Delegates to `GraphWriter.save_many`; records per-record failures in `IngestReport` |
| `query(cypher, params=None) -> QueryResult` | Runs an openCypher read through the client while showing `spinner("graph query")`; sends `limit=-1` (see client) |
| `close() -> None` | Calls `client.close()` when the client exposes it; `ArcadeDBClient.close()` is a no-op because it keeps no connection pool |

`Vordb` does not run `ensure_schema()` automatically; call it before first
writes or run `vordb schema ensure`. Schema DDL uses `sql` and therefore needs
an account with `updateSchema`.

### `ContextClosable` (`vordb.context`)

Base class for objects that own a connection: `close()` is an overridable
no-op, `__enter__()` returns `self`, and `__exit__(*exc_info)` calls `close()`
even when the block raises. `Vordb`, `ArcadeDBClient` and metadata helpers that
implement `close` inherit this pattern. It is not exported from
`vordb.__init__`; import `from vordb.context import ContextClosable` if you
need the mixin.

## What to avoid

- **Do not skip credentials or hard-code passwords.** `connect()` reads
  netrc; `url` and `database` overrides are supported but credentials still
  come from the netrc entry for the URL host.
- **Do not call `save` before the schema exists.** The first insert fails on
  unknown vertex/property types; run `runtime.ensure_schema()` or
  `vordb schema ensure`.
- **Do not treat `Vordb.query` as a write path.** It uses the `/query` read
  route; use `runtime.client.command(...)` or a writer for writes.
- **Do not assume `close()` is idempotent network cleanup.** The HTTP client
  uses one request per call and keeps no pool; `close()` exists for lifecycle
  symmetry and future clients.
- **Do not access `.index` unless Spark Connect is configured.** The property
  opens the default Spark session on first use; pure graph workflows do not
  need it.

## Extend or change it

- Inject a test double by constructing `Vordb(client)` with a fake
  `GraphExecutor`; avoid monkeypatching network modules. `Vordb` delegates all
  graph work through that client.
- Add a new runtime convenience only if it composes existing client/writer/
  reader operations; keep the four ownership areas (schema, writes, queries,
  index) clear. Update `vordb.__init__.__all__` if it becomes a supported
  export.
- Regression tests: [`tests/test_runtime.py`](../../tests/test_runtime.py)
  covers endpoint/credential resolution, save/query delegation, schema ensure,
  close and context manager; [`tests/test_cli.py`](../../tests/test_cli.py)
  covers CLI schema and graph commands through `Vordb.connect`.

Next: read the underlying [Graph writes](graph-writes.md) or [Graph reads](graph-reads.md).
