# `vordb.graph.writer`: `GraphWriter` and `IngestReport`

`GraphWriter` writes one `Data` record at a time: classify by identity key and
content hash, upsert the vertex, write its spatial anchor and link it with
`where`. Identical records skip; changed records update in place. `IngestReport`
counts outcomes for `save_many`.

## Where it fits

You are here: `Data` record → **`GraphWriter.save`** → ArcadeDB `Data` and
spatial vertices/edges. See the
[package overview](../overview.md#where-it-fits) and the
[architecture write diagram](../architecture.md#write-path-for-one-record).

Callers: `Vordb.save` and `Vordb.save_many` delegate here; scripts use
`Vordb.save`; tests use a fake executor. For batched source ingest with
`where`-edge replacement and spatial deduplication, `vordb-io` uses its own
`BatchWriter`. See [Graph client](graph-client.md) for the executor and
[Cypher fragments](graph-cypher.md) for statements.

## Try it

Offline with an in-memory executor stub; no ArcadeDB needed:

```python
from vordb import Data, GraphWriter
from vordb.graph.client import QueryResult


class MemoryClient:
    def __init__(self) -> None:
        self.records: dict[str, str] = {}
        self.calls: list[str] = []

    def query(self, cypher: str, params=None) -> QueryResult:
        key = params["key"]
        rows = ({"hash": self.records[key]},) if key in self.records else ()
        return QueryResult(rows=rows)

    def command(self, cypher: str, params=None) -> QueryResult:
        self.calls.append(cypher)
        if "MERGE (d:Data" in cypher:
            self.records[params["key"]] = params["props"]["hash_value"]
        return QueryResult()

    def sql(self, statement: str, params=None) -> QueryResult:
        return QueryResult()


class Reading(Data):
    dataset = "demo"
    identity_fields = ("reading_id",)

    def __init__(self, reading_id: int, value: float) -> None:
        self.reading_id = reading_id
        super().__init__({"value": value})


client = MemoryClient()
writer = GraphWriter(client)
first = Reading(1, 1.0)
print(writer.save(first))
print(writer.save(Reading(1, 1.0)))
print(writer.save(Reading(1, 2.0)))
print(len(client.records), len(client.calls) > 0)
```

Expected output:

```text
inserted
skipped
updated
1 True
```

The stub follows the one query `GraphWriter` issues by key; a real client
executes the shared fragments against ArcadeDB. With a live session:
`with Vordb.connect() as runtime: runtime.save(record)` writes and returns the
same three action strings.

## Contract

### `GraphWriter(client: GraphExecutor)`

- `save(record: Data) -> str`:
  1. Canonicalizes `record.to_properties()`; rejects `bytes` anywhere in the
     mapping with `IngestError` (other unsupported values raise
     `ValidationError` from `canonical`).
  2. Queries `MATCH (d:Data {identity_key: $key}) RETURN d.hash_value AS hash`.
     No row → `"inserted"`; matching hash → returns `"skipped"` **without
     writing**; different hash → `"updated"`.
  3. Commands `UPSERT_DATA` with `$key` and `$props` (`MERGE` on identity key,
     `SET d += props`).
  4. Calls `_link_space(record)` (below). The method returns `"inserted"`,
     `"updated"` or `"skipped"`; it can also raise `ValidationError` (bad
     data/property), `IngestError` (binary values) or `ConnectionError` from
     the client.
- `_link_space(record)` behavior (via `command`):
  - `space is None`: no edge or spatial vertex.
  - `Polity`: upserts `Polity` with `space.properties()`, then
    `LINK_WHERE_POLITY` (`d)-[:where]->(c)`).
  - `Point`, `Priogrid`, `H3`: reads `stamps["lat"]`, `stamps["lon"]`,
    `stamps["priogrid_gid"]` and `h3_r00`..`h3_r06`; commands `UPSERT_POINT`
    first, then `UPSERT_PRIOGRID`, `UPSERT_H3` for all seven cells,
    `LINK_POINT_PRIOGRID` and `LINK_POINT_H3`, and finally `LINK_WHERE_POINT`.
    This order is mandatory: linking before the point exists silently matches
    no row and drops all eight containment edges.
  - Updating a record's space merges the new `where` edge; `GraphWriter` does
    not delete a previous `where` edge (unlike `vordb-io` batch updates). Move
    a record by editing identity/source data or use a batch writer that
    replaces edges if the old anchor must disappear.
- `save_many(records, *, progress=True) -> IngestReport`: iterates one record
  at a time, counts `inserted`/`updated`/`skipped` from each action, catches
  only `(ValidationError, IngestError)`, increments `rejected` and appends
  `str(exc)` to `errors`; other exceptions propagate. Shows a tqdm `Data` bar
  with known total when `records` is `Sized` and `progress=True`; returns the
  report. It does not batch transactions, so one record is one or more HTTP
  requests.

### `IngestReport` (`vordb.graph.writer`)

Dataclass with mutable defaults: `inserted: int = 0`, `updated: int = 0`,
`skipped: int = 0`, `rejected: int = 0`, `errors: list[str] = []`.
`save_many` fills it; callers inspect counts and per-record errors. Note
`vordb_io.ingest.IngestReport` is a separate dataclass in `vordb-io` with
counts/verification/assets; import the intended one explicitly.

## What to avoid

- **Do not call `save()` before schema ensure.** `UPSERT_DATA` and spatial
  types/properties must exist (`runtime.ensure_schema()` or
  `vordb schema ensure`).
- **Do not store `ImageData` / raw bytes through `GraphWriter`.** It raises
  `IngestError`; add an encoder before writing binary values.
- **Do not rely on `save_many` to roll back on failure.** It records rejected
  records and continues; earlier records are already stored. Re-running is
  safe because unchanged records skip by hash.
- **Do not use `save_many` for high-volume ingest loops if per-record HTTP
  round trips are too slow.** Use batched `vordb-io` writers or bulk
  `GraphIngester` for spatial vertices; keep `GraphWriter` for single records
  and modest batches.
- **Do not change an existing record's space and expect the old `where` edge
  to disappear.** `GraphWriter` merges the new edge; use a writer that deletes
  and re-links edges or clean up explicitly in a controlled migration.

## Extend or change it

- Add a new `SpatialEntity` branch in `_link_space` and add the matching
  shared fragment in `graph/cypher.py`; keep Point upsert before containment
  links and test call order in [`tests/test_graph.py`](../../tests/test_graph.py).
  The test `test_point_upsert_precedes_its_cell_links` protects this invariant.
- To handle a new value type, extend `canonical()`/`hashing` or add an explicit
  encoder in `_properties`; never silently drop a value.
- Regression tests: [`tests/test_graph.py`](../../tests/test_graph.py) covers
  classification, Data upsert payload, space anchors, point upsert order,
  binary refusal and batch report counting.

Next: read stored records with [Graph reads](graph-reads.md) or see batched
metadata spatial writes in [Graph ingest](graph-ingest.md).
