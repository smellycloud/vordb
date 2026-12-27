# `vordb.graph.client`: ArcadeDB HTTP client and statement surface

`ArcadeDBClient` sends openCypher reads, openCypher writes and SQL/DDL to one
ArcadeDB database over the documented HTTP API with HTTP Basic auth.
`GraphExecutor` is the three-method protocol the rest of `vordb` depends on,
so tests and callers can substitute a fake executor.

## Where it fits

You are here: schema, writer, reader, ingester, asset writer → **`GraphExecutor`
/ `ArcadeDBClient`** → ArcadeDB `POST /api/v1/{query|command}/{database}`. See
the [package overview](../overview.md#where-it-fits) and
[architecture write path](../architecture.md#write-path-for-one-record).

Callers: `runtime.Vordb.connect` builds `ArcadeDBClient` with netrc credentials;
`SchemaManager`, `GraphWriter`, `GraphReader`, `GraphIngester`, `AssetWriter`,
`cli` and `vordb-io` use `query`, `command` and `sql`. Tests:
[`tests/test_client.py`](../../tests/test_client.py) and
[`tests/test_runtime.py`](../../tests/test_runtime.py).

## Try it

Requires ArcadeDB and credentials for its host (`vordb login you@example.org`
or `vordb login you@example.org --host 127.0.0.1:2480`). Run from `vordb/`.

```python
from vordb import Vordb

with Vordb.connect(timeout=10) as runtime:
    client = runtime.client
    print(client.query("RETURN 1 AS value").rows)
```

Expected output:

```text
({'value': 1},)
```

`QueryResult.rows` is a tuple of dicts; printing it shows Python's tuple-of-dict
format.

## Contract

### `GraphExecutor` (Protocol)

```python
query(cypher: str, params: Mapping[str, Any] | None = None) -> QueryResult
command(cypher: str, params: Mapping[str, Any] | None = None) -> QueryResult
sql(statement: str, params: Mapping[str, Any] | None = None) -> QueryResult
```

Any object with these three methods can be injected into `SchemaManager`,
`GraphWriter`, `GraphReader`, `GraphIngester`, `AssetWriter`, `Vordb` and
batch writers. Tests use fakes that record calls and return `QueryResult`.

### `QueryResult`

```python
class QueryResult(NamedTuple):
    rows: tuple[dict[str, Any], ...] = ()
    returned: int = 0
    truncated: bool = False
```

`rows` contains only result entries that are JSON objects (`dict`); `returned`
is the server `returned` value or `len(rows)`; `truncated` reflects the server
flag. `ArcadeDBClient` always sends `limit=-1` so the server's default 20,000
row cap does not silently truncate reads; callers such as retriever panels
still reject `truncated=True`.

### `ArcadeDBClient(base_url, database, *, auth=None, timeout=30.0)`

- `base_url` is stripped of trailing `/`; `database` must be non-empty or
  `ValidationError` is raised. `auth` is an optional `(user, password)` tuple;
  if present, every request carries `Authorization: Basic <base64>`.
- `timeout` is passed to `urllib.request.urlopen` in seconds.
- `close()` is a no-op: the HTTP client keeps no connection pool.
- `query(cypher, params=None)` — `POST /api/v1/query/{database}` with
  `language: "cypher"`.
- `command(cypher, params=None)` — `POST /api/v1/command/{database}` with
  `language: "cypher"`.
- `sql(statement, params=None)` — `POST /api/v1/command/{database}` with
  `language: "sql"`.
- Every payload contains `command`, `language` and `limit: -1`; `params` is
  included only when truthy. JSON request bodies are UTF-8; responses are
  decoded UTF-8 JSON; non-dict entries in `result` are dropped.

Error mapping (all raise `ConnectionError` with context):

| Failure | Message shape | Recovery |
| --- | --- | --- |
| `urllib.error.HTTPError` | `ArcadeDB <code>: <server detail>` where detail comes from JSON `detail`, `error` or the HTTP reason | Inspect server log; for 500 read the detail such as heap or lock error |
| `urllib.error.URLError` | `ArcadeDB unreachable at <base_url>: <reason>` | Start the service or fix the configured URL/network |
| `http.client.HTTPException` | `ArcadeDB closed the connection: <exception>` | Retry after checking server state; existing-property DDL refusal is tolerated by schema ensure |
| `json.JSONDecodeError` | `ArcadeDB returned malformed JSON` | Check the endpoint actually returns ArcadeDB JSON (proxy or wrong port) |

`base_url` must include scheme (`http://` or `https://`); `urllib` scheme is
not restricted by the client beyond configuration, so keep endpoints local or
TLS-protected as configured.

## What to avoid

- **Do not omit `limit` or rely on the server default 20,000 rows.**
  `ArcadeDBClient` sets `limit=-1` deliberately; raw queries and grouped panels
  would silently stop at 20k and set `truncated=True`. Check `truncated` if you
  add a new client path.
- **Do not send user input as Cypher string interpolation.** Use `params` with
  bound `$names`, as `GraphReader` does; readers also validate property names
  against schema-declared `DATA_NAMES`. Table identifiers in SQL are validated
  by `metadata.tables.qualified`.
- **Do not use `/query` for writes.** `query` is the read route; use `command`
  or `sql` for writes and DDL.
- **Do not embed credentials in `base_url` or config.** Pass `auth` from
  `vordb.auth.credentials`/`Vordb.connect`; never log headers.
- **Do not catch `ConnectionError` broadly in retry loops without checking the
  message.** A 500 from Java heap exhaustion is a real server failure; retrying
  can add load. Fix memory or reduce batch pressure instead.

## Extend or change it

- To add a statement helper, implement it on top of `query`/`command`/`sql`
  with bound params and `GraphExecutor` compatibility; update every fake
  executor implementing the protocol only if you add a new protocol method.
- If you change route, payload or row filtering, update
  [`tests/test_client.py`](../../tests/test_client.py) routing/auth/result/error
  tests and verify against the pinned ArcadeDB HTTP API (`26.11.1`).
- Regression tests: [`tests/test_client.py`](../../tests/test_client.py)
  checks routes/languages, `limit=-1`, optional params, auth header, empty
  database rejection, row parsing, server detail, unreachable and malformed
  JSON errors. [`tests/test_runtime.py`](../../tests/test_runtime.py) checks
  `Vordb.connect` credential resolution.

Next: declare graph types in [Graph schema](graph-schema.md) or send writes via
[Graph writes](graph-writes.md).
