# `vordb.retrievers.base`: `BaseRetriever`, Spark sessions and time panels

`BaseRetriever` owns the shared DataFrame retrieval mechanics: a lazily opened
Spark Connect session, catalog-qualified table names, inclusive `Time` range
expansion into panel rows and Pandera validation through `checked()`. Concrete
retrievers subclass it and add SQL/DataFrame methods.

## Where it fits

You are here: caller asks for a Spark DataFrame over Iceberg metadata or a
source panel → **`BaseRetriever` helpers** → Spark SQL / `createDataFrame` →
validated DataFrame. See the [package overview](../overview.md#where-it-fits).

Callers: `MetadataRetriever` overrides `polities`, `un_m49`, etc.;
`vordb-io` source retrievers subclass `BaseRetriever` for event/aggregate
panels. Tests:
[`tests/test_metadata_retriever.py`](../../tests/test_metadata_retriever.py#L63)
(TimePanelTest and PanderaSchemaTest) and
[`tests/test_metadata_commands.py`](../../tests/test_metadata_commands.py).

## Try it

Offline methods need no Spark:

```python
from vordb import BaseRetriever, Time

rows = BaseRetriever.time_rows(Time(year=2020), Time(year=2021))
print(len(rows), [row["year_id"] for row in rows])
print(BaseRetriever.time_key(Time(year=2020, month=1), Time(year=2020, month=2)))
try:
    BaseRetriever.time_key(Time(year=2020), Time(year=2020, month=1))
except Exception as exc:
    print(type(exc).__name__, exc)
```

Expected output:

```text
2 [2020, 2021]
month_id
ValidationError start and end must use the same precision, got year and month
```

Live DataFrame use needs Spark Connect and built metadata tables; see
[MetadataRetriever](metadata-retriever.md) for a live call.

## Contract

### `SparkSessionLike` (Protocol)

Defines `sql(statement: str) -> Any` and `createDataFrame(rows: Any, schema:
Any = None) -> Any`. The protocol keeps tests independent of pyspark imports;
real sessions come from `metadata.commands.spark_session()`.

### `BaseRetriever(spark=None, *, catalog=None, validate=True)`

- Constructor rejects an explicitly empty `catalog` with `ValidationError`;
  `spark=None` and `catalog=None` are allowed and resolved lazily on first
  access. `validate=False` disables Pandera checks for all `checked()` calls
  (useful for smoke/debug; production defaults to validation).
- `spark` property: returns injected session or lazily opens
  `vordb.metadata.commands.spark_session()`; cached on the instance.
- `catalog` property: returns injected catalog or lazily loads
  `Settings.load().catalog`; cached on the instance.
- `table(name: str) -> str`: returns `metadata.tables.qualified(name,
  self.catalog)` (validates identifier segments; raises `ValidationError` for
  bad names).
- `sql(statement: str) -> DataFrame`: `self.spark.sql(statement)`; returns a
  PySpark DataFrame (typed under `TYPE_CHECKING`).
- `read(name: str) -> DataFrame`: `SELECT * FROM <catalog>.<name>`.
- `time_key(start, end) -> str` (staticmethod): requires both are `Time`
  instances (else `ValidationError`), requires equal precisions (else
  `ValidationError` naming both), returns `f"{start.precision}_id"`
  (`year_id`, `month_id`, `week_id` or `day_id`).
- `time_rows(start, end) -> list[dict[str, Any]]` (classmethod): expands the
  inclusive range using the precision id (year → `Time(year=v)`; month →
  `Time(month_id=v)`; week → `Time(week_id=v)`; day → `Time(day_id=v)`),
  returns `[time.to_properties() for time in times]`. Mixed precision raises
  `ValidationError` from `time_key`; a reversed range produces no rows and
  raises `ValidationError("Time range does not produce <key>")` when checking
  the first row.
- `time_panel(start, end) -> DataFrame`: `spark.createDataFrame(
  time_rows(start, end))`; one row per time key.
- `with_time(frame, start, end) -> DataFrame`: `frame.crossJoin(time_panel(...))`;
  multiplies frame rows by the inclusive time range.
- `checked(frame, schema: pandera.pyspark.DataFrameSchema) -> DataFrame`:
  when validation is enabled calls `schema.validate(frame, lazy=False)`;
  returns the validated frame. Pandera `SchemaError`/`SchemaErrors` become
  `ValidationError` naming `schema.name` or `"DataFrame"`. `lazy=False` is
  required because Spark Connect 4.1.4 silently accepts missing or mistyped
  columns in lazy mode.

### Package exports on `vordb.retrievers`

`vordb.retrievers.__all__` exports `BaseRetriever` and `MetadataRetriever`.
The private `SparkSessionLike` protocol here is not exported at package level;
`MetadataRetriever` is also re-exported lazily from `vordb.metadata`.

## What to avoid

- **Do not use `lazy=True` Pandera validation.** The pinned Spark Connect
  4.1.4 accepts missing/mistyped columns lazily; `checked()` uses `lazy=False`
  and wraps failures in `ValidationError`.
- **Do not pass mixed-precision time anchors to a panel method.** Validate and
  normalize to the panel precision first; `time_key` rejects mismatches.
- **Do not assume a reversed time range is empty without error.** `time_rows`
  raises `ValidationError` because no key row is produced; validate
  `start <= end` in caller input or let it raise.
- **Do not instantiate a new Spark session in a retriever subclass.** Use
  `self.spark`/`self.sql`/`self.read`; `spark_session()` pins the Sedona join
  configuration required on Spark 4.1.4.
- **Do not skip `checked()` for new DataFrame methods.** Schema drift must
  surface as `ValidationError`; add/update a schema in `retrievers/schemas.py`
  and regenerate docstrings.

## Extend or change it

- Build a new retriever by subclassing `BaseRetriever`, injecting optional
  `spark`/`catalog` for tests, defining Pandera schemas in `retrievers/schemas`
  and wrapping every public DataFrame return in `self.checked(...)`.
- Add a precision only together with `Time`, `time_rows`, `schemas._TIME_BY_PRECISION`
  and tests for each panel key.
- Regression tests: [`tests/test_metadata_retriever.py`](../../tests/test_metadata_retriever.py)
  covers year/month/week/day rows, mixed precision and reversed range
  rejection, schema table freshness, `checked()` wrapping/disable and every
  Pandera column having a description.

Next: use these helpers in [MetadataRetriever](metadata-retriever.md) or read
the schemas in [Retriever schemas](retriever-schemas.md).
