# `vordb.time`: `Time` anchors and 1980-epoch ids

`Time` normalizes one temporal anchor at year, month, week or day precision into
properties stored on a `Data` vertex. It creates no time vertex and requires no
services.

## Where it fits

You are here: timestamp or panel key → **`Time` anchor** → `Data` temporal
properties and `BaseRetriever.time_panel` rows. See the
[package overview](../overview.md#where-it-fits) and
[architecture write path](../architecture.md#write-path-for-one-record).

`Data` accepts a `Time` as `time`; `MetadataRetriever` methods take inclusive
`start` and `end` `Time` anchors; `BaseRetriever.time_rows` expands a range into
property rows for a Spark time panel. Tests live in
[`tests/test_time.py`](../../tests/test_time.py) and panel tests in
[`tests/test_metadata_retriever.py`](../../tests/test_metadata_retriever.py).

## Try it

```python
from vordb import Time

month = Time(year=2024, month=3)
from_month_id = Time(month_id=month.month_id)
day = Time(day_id=1)

print(month.precision, month.year, month.month, month.month_id, month.year_id)
print(from_month_id.to_properties() == month.to_properties())
print(day.precision, day.day_id, day.to_properties()["day_id"])
print(month.decade, month.century)
print(sorted(month.to_properties()))
```

Expected output:

```text
month 2024 3 531 2024
True
day 1 1
2020 21
['month', 'month_id', 'precision', 'year_id']
```

`month_id=531` is the 531st month from January 1980 (`1980-01` is 1). `day_id=1`
is 1980-01-01. `Time(day_id=1)` has day precision with its date fields derived
from that date (not all dates are shown in the example); the `sorted(...)` line
shows the sparse property keys for month precision.

## Contract

```python
Time(
    dt: datetime | None = None,
    *,
    year: int | None = None,
    month: int | None = None,
    day: int | None = None,
    week: tuple[int, int] | None = None,
    month_id: int | None = None,
    week_id: int | None = None,
    day_id: int | None = None,
)
```

Accepted input forms, in precedence order:

1. `dt` (`datetime`, converted to date) → day precision; if `day_id` is also
   given it must equal the date's id.
2. `day_id` → day precision from `1980-01-01 + (day_id - 1)` days; if
   `year`, `month` and `day` are also all given they must agree.
3. `year`, `month`, `day` → day precision; invalid calendar dates raise
   `ValidationError`.
4. `week_id` → week precision from the first ISO week of 1980 onward.
5. `week=(iso_year, iso_week)` → week precision, ISO week `1..53`.
6. `month_id` → month precision from January 1980.
7. `year`, `month` → month precision, month `1..12`.
8. `year` → year precision.

No usable representation raises `ValidationError`; non-positive ids raise
`ValidationError`. All non-null fields are exposed as attributes:
`precision`, `year`, `month`, `day`, `iso_week_year`, `iso_week`, `month_id`,
`week_id`, `day_id`, `decade`, `century`. `year_id` is a property alias for
`year`. Decades are `(year // 10) * 10` and centuries use
`(year - 1) // 100 + 1` (2001 starts the 21st century).

### `Time.year_id`

Returns `year`, the denormalized graph column name used by year panels.

### `Time.to_properties()`

Returns every non-null property among `precision`, `month`, `month_id`,
`iso_week`, `iso_week_year`, `week_id`, `day`, `day_id` and `year_id`. Null
fields are omitted, so year precision contains only `precision` and `year_id`.
Empty property sets never occur for a valid anchor.

`Time.__repr__()` prints `Time(precision=..., year=..., month=..., day=...)`.
Week precision stores an estimated `month` clamped to `1..12` from the ISO week;
use `week_id` or `iso_week*` for exact week filters.

Constants: `BASE_YEAR = 1980`, `Precision = Literal["year", "month", "week",
"day"]`.

## What to avoid

- **Do not mix precisions in one panel.** `BaseRetriever.time_key(start, end)`
  rejects mismatched precisions; use the same precision on both anchors.
- **Do not use a generic `time_id` column.** The panel key is `year_id`,
  `month_id`, `week_id` or `day_id` for the chosen precision.
- **Do not pass `day_id` and a contradictory date or datetime.** Validate your
  data time once before constructing; contradictions raise `ValidationError`.
- **Do not expect `year` to be absent for month/day/week precision.** It is
  populated for retrieval; use `precision` to choose the key.

## Extend or change it

- Add a precision only with a matching id column, `BaseRetriever.time_rows`
  expansion branch, retriever schemas and `_TIME_BY_PRECISION` updates; regenerate
  schema docstrings with `python _tools/render_schema_docs.py`.
- Preserve `_PROPERTY_FIELDS` names unless you also change graph schema
  `_TIME_PROPERTIES` in `graph/schema.py`.
- Regression tests: [`tests/test_time.py`](../../tests/test_time.py) covers
  offsets, round trips, validation, derived fields and sparse properties;
  [`tests/test_metadata_retriever.py`](../../tests/test_metadata_retriever.py)
  covers time panel expansion and rejected mixed ranges.

Next: see how a `Time` value is stored on [Data](data.md) or joined by
[`BaseRetriever`](retrievers-base.md).
