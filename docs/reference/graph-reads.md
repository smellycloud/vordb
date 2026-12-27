# `vordb.graph.reader`: bounded, filtered `Data` reads

`GraphReader` reads `Data` vertices by declared property filters or by
`identity_key`. Unlike raw `GraphExecutor.query`, its filter names are checked
against the declared schema and every query carries a positive `limit`, so a
caller cannot inject Cypher through a filter name or request an unbounded read.

## Where it fits

You are here: caller wants stored `Data` → **`GraphReader.data` /
`by_identity`** → bound openCypher query → ArcadeDB → property mappings. See
the [package overview](../overview.md#where-it-fits).

Caller: `Vordb` exposes `runtime.reader = GraphReader(client)`; callers and
tests use it for identity lookups and filtered reads. `GraphWriter` reads
hashes directly through the client. Tests:
[`tests/test_graph.py`](../../tests/test_graph.py#L205) and
[`tests/test_runtime.py`](../../tests/test_runtime.py).

## Try it

Offline with a recording stub:

```python
from vordb import GraphReader
from vordb.graph.client import QueryResult


class Client:
    def __init__(self) -> None:
        self.last = None

    def query(self, cypher: str, params=None) -> QueryResult:
        self.last = (cypher, params)
        return QueryResult(rows=({"dataset": "demo", "value": 1},))

    def command(self, cypher: str, params=None) -> QueryResult:
        return QueryResult()

    def sql(self, statement: str, params=None) -> QueryResult:
        return QueryResult()


client = Client()
reader = GraphReader(client)
print(reader.data(dataset="demo", limit=5))
print(client.last[1])
try:
    reader.data(unknown_property=1)
except Exception as exc:
    print(type(exc).__name__, exc)
```

Expected output:

```text
[{'dataset': 'demo', 'value': 1}]
{'dataset': 'demo', 'limit': 5}
ValidationError Unknown Data properties: ['unknown_property']
```

With a live session: `with Vordb.connect() as runtime:
runtime.reader.by_identity(record.identity_key)` returns the stored row dict or
`None`. See [Graph client](graph-client.md) for the live connection example.

## Contract

### `GraphReader(client: GraphExecutor)`

- `data(*, limit=100, **filters) -> list[dict[str, Any]]`:
  - `filters` keys must all be in `schema.DATA_NAMES` (declared `Data`
    properties); unknown keys raise `ValidationError` listing the sorted
    unknown names. `limit < 1` raises `ValidationError`.
  - Builds `MATCH (d:Data) WHERE d.<name> = $<name> AND ... RETURN d LIMIT
    $limit` with every filter value and `limit` as bound params, then returns
    `[dict(row) for row in client.query(...).rows]`.
  - With no filters the `WHERE` clause is omitted. There is **no `ORDER BY`
    clause** in the statement, so result order is whatever ArcadeDB returns;
    do not rely on newest-first ordering even though an older docstring phrase
    says "newest key first". Add explicit ordering if your caller needs it.
  - Filters can use any declared `Data` property (`dataset`, `identity_key`,
    `hash_value`, `adm0_a3`, grid stamps, time fields, provenance/governance
    fields); dynamic payload columns such as a source-specific event id are not
    in `DATA_NAMES` and therefore cannot be filtered through this method. Use a
    raw parameterized `runtime.query` query for those.
- `by_identity(identity_key: str) -> dict[str, Any] | None`:
  - Empty key raises `ValidationError`.
  - Runs `MATCH (d:Data {identity_key: $key}) RETURN d LIMIT 1`; returns
    `dict(rows[0])` or `None` when absent.
  - No other cleanup or validation of the key format; it is bound as a
    parameter, not interpolated.

Both methods call `client.query`; `GraphReader` never writes and does not catch
`ConnectionError` from the client.

## What to avoid

- **Do not pass a source-specific payload column as a `**filters` keyword.**
  Only schema-declared `DATA_NAMES` are accepted; the method raises
  `ValidationError` rather than building an arbitrary property expression.
  Use `Vordb.query` with `$params` for dynamic payload filters.
- **Do not expect deterministic ordering from `data()`.** No `ORDER BY` exists;
  sort callers in Python or issue an explicit query with `ORDER BY` and a
  bound limit if order matters.
- **Do not use `by_identity()` on an empty string as an existence probe.** It
  raises `ValidationError`; construct a proper key with `Data.identity_key` or
  check for `None`.
- **Do not bypass the `limit` validation with `limit=0` or negative numbers.**
  It raises `ValidationError`; choose at least 1 and page if needed.
- **Do not assume `data()` returns every match when omitted limit uses the
  default 100.** Pass an explicit limit or check result length.

## Extend or change it

- Add a new query method as a thin wrapper over `client.query` with bound
  params, schema-validated property names and a positive limit; if it filters
  on a new fixed property, add that property to `graph/schema.py` so it enters
  `DATA_NAMES`.
- If deterministic order is required by callers, add `ORDER BY` to the
  statement (and update the docstring), with a test that checks the generated
  Cypher and params in [`tests/test_graph.py`](../../tests/test_graph.py).
- Regression tests: [`tests/test_graph.py`](../../tests/test_graph.py) covers
  invalid read rejection, bound filter parameters and missing/empty identity
  handling.

Next: see the writer in [Graph writes](graph-writes.md) or the shared client in
[Graph client](graph-client.md).
