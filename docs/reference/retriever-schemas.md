# `vordb.retrievers.schemas`: Pandera schemas and generated column tables

This module declares one strict Pandera `DataFrameSchema` per retriever
result, plus factories for precision-dependent time panels and a compact
`schema_doc()` renderer used by retriever docstrings. `BaseRetriever.checked`
validates every returned frame with `lazy=False`; a shape or type mismatch
raises `ValidationError`.

## Where it fits

You are here: retriever SQL builds a frame → **Pandera schema validation** →
typed DataFrame; schema declarations also generate Markdown column tables in
retriever docstrings. See the [package overview](../overview.md#where-it-fits)
and [MetadataRetriever](metadata-retriever.md).

Callers: `retrievers.metadata` imports the schema constants and factories;
`_tools/render_schema_docs.py` reads `_DOCUMENTED_SCHEMAS` through
`schema_doc()` to rewrite docstring tables. Tests:
[`tests/test_metadata_retriever.py`](../../tests/test_metadata_retriever.py#L107)
(PanderaSchemaTest) checks current docstring tables, failure wrapping,
validation disable and descriptions on every column.

## Try it

Offline schema inspection:

```python
from vordb.retrievers.schemas import H3_CELLS_SCHEMA, panel_schema, schema_doc

schema = panel_schema("polity_h3", "month")
print(sorted(schema.columns)[:5])
print("share" in schema.columns, "day_id" in schema.columns)
print(schema_doc(H3_CELLS_SCHEMA))
```

Expected output:

```text
['adm0_a3', 'dominance_score', 'h3_index', 'is_dominant', 'month']
True False
Columns: `h3_index` (LongType(), required) H3 cell index; `resolution` (IntegerType(), required) H3 resolution;
```

## Contract

### Schema constants

All are `pandera.pyspark.DataFrameSchema` instances with `strict=True` (extra
columns are rejected, every column carries a description and nullability).

| Constant | Used by | Columns / contract |
| --- | --- | --- |
| `POLITIES_SCHEMA` | `MetadataRetriever.polities(with_neighbours=True)` | 27 Natural Earth polity columns (`adm0_a3` required; identifiers, names, geometry WKB, bbox, area, source version/checksum) plus required `neighbours` (`ArrayType(StringType(), False)`) and `neighbour_count` (int) |
| `POLITIES_WITHOUT_NEIGHBOURS_SCHEMA` | `polities(with_neighbours=False)` | Same 27 polity columns without neighbour columns |
| `POLITIES_DOC_SCHEMA` | Documentation generator only | Polity columns plus optional documented `neighbours`/`neighbour_count` (both `required=False`) |
| `UN_M49_SCHEMA` | `MetadataRetriever.un_m49` | 15 string columns; `m49_code` required, rest nullable |
| `PRIOGRIDS_SCHEMA` | `MetadataRetriever.priogrids` | `gid` long, `row` int, `col` int, `resolution` double, `centroid_lat` double, `centroid_lon` double, `geometry` string; all required |
| `H3_CELLS_SCHEMA` | `MetadataRetriever.h3_cells` | `h3_index` long required, `resolution` int required |
| `PRIOGRID_PANEL_DOC_SCHEMA`, `H3_PANEL_DOC_SCHEMA`, `POLITY_PRIOGRID_DOC_SCHEMA`, `POLITY_H3_DOC_SCHEMA` | Documentation generator for panels | Base columns for each panel plus optional all time columns and required `precision` |
| `NEIGHBOURS_DOC_SCHEMA` | Documentation generator for neighbours | `polity`, `neighbour`, `shared_border_m`, `shared_border_km`, `source_version`, `source_checksum` plus optional all time columns and `precision` |

### `panel_schema(name: str, precision: str) -> DataFrameSchema`

Returns a strict schema for one of four panel names:
`"priogrid_polity_assignments"`, `"h3_polity_assignments"`,
`"polity_priogrids"`, `"polity_h3"`. `precision` must be one of `"year"`,
`"month"`, `"week"`, `"day"`; unknown names or precisions raise `KeyError`
from the lookup tables. Each base includes `share`, `is_dominant`,
`overlap_area_km2`, `dominance_score` (nullable) plus cell/polity keys; time
columns required for the precision are appended plus required `precision`
string:

| Precision | Required time columns |
| --- | --- |
| `year` | `year_id` |
| `month` | `year_id`, `month`, `month_id` |
| `week` | `year_id`, `month`, `month_id`, `iso_week_year`, `iso_week`, `week_id` |
| `day` | all week columns plus `day`, `day_id` |

### `neighbours_schema(precision: str | None) -> DataFrameSchema`

With `precision=None` returns the neighbour base columns only
(`polity_neighbours`). Otherwise returns the neighbour panel schema with the
required time columns for that precision (`polity_neighbours_panel`). Unknown
precision raises `KeyError`.

### `polities_schema(*, with_neighbours: bool) -> DataFrameSchema`

Returns `POLITIES_SCHEMA` when true, otherwise
`POLITIES_WITHOUT_NEIGHBOURS_SCHEMA`.

### `schema_doc(schema: DataFrameSchema) -> str`

Serializes a schema with `schema.to_json()` and renders a compact Markdown
column summary: base columns grouped six per line as ``Columns: `name`
(dtype, required|nullable) description; ...`` and, when time columns exist, a
blank line followed by ``Time columns: ...``. Time names are the eight
`_TIME_TYPES` plus `precision`. The output is deterministic and is embedded
verbatim into each `MetadataRetriever` method docstring.

Private but relevant constants: `_TIME_TYPES` maps the eight time columns to
(type, description); `_TIME_BY_PRECISION` lists which time columns each
precision requires; `_PANEL_BASES` defines panel base columns; `_DOCUMENTED_SCHEMAS`
holds the doc-generator variants.

## What to avoid

- **Do not change a retriever column without updating its schema and running
  the renderer.** From the `vordb/` package root run
  `python _tools/render_schema_docs.py`; the docstring test
  `test_dataframe_methods_have_current_schema_tables` fails on stale Markdown
  tables.
- **Do not use `strict=False` or `lazy=True` to hide drift.** Retriever
  contracts rely on strict columns and eager validation (`BaseRetriever.checked`
  calls `schema.validate(frame, lazy=False)`); Spark Connect 4.1.4 silently
  accepts mismatch in lazy mode.
- **Do not omit a `description` on a new column.** The schema test requires
  every column to document itself; put the explanation in the schema column
  definition, not only in prose.
- **Do not treat the documentation schema constants as validation schemas.**
  `*_DOC_SCHEMA` mark some columns optional so all time precisions can be
  documented together; runtime validation uses `panel_schema(name, precision)`
  with required time columns for that precision.
- **Do not use pipe-delimited ad hoc lines for new columns without checking
  the duplication gate.** `jscpd` treats repeated `_column(...)` blocks as
  clones; existing code uses a pipe-delimited spec for polity columns to keep
  declarations compact and non-cloned.

## Extend or change it

- Add a retriever result: add its base columns to a new schema (or
  `_PANEL_BASES` entry) with descriptions and nullability, export it in
  `__all__`, add a `MetadataRetriever` method using
  `self.checked(frame, ...)`, then run `python _tools/render_schema_docs.py`.
- Change a column description or dtype in the schema and regenerate docstrings;
  do not hand-edit `MetadataRetriever` column tables.
- Regression tests: [`tests/test_metadata_retriever.py`](../../tests/test_metadata_retriever.py)
  covers docstring table freshness, `checked()` wrapping and disable, and
  descriptions on every Pandera column.

Next: see the methods these schemas validate in [MetadataRetriever](metadata-retriever.md)
or the helper that calls `checked` in [Retriever base](retrievers-base.md).
