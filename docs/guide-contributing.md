# Contributing: extend `vordb` without breaking its contracts

Make the smallest change that satisfies the package rules, update the
regression test that protects the behaviour, and run `python _tools/check.py`
from the `vordb/` package root before committing. For documentation changes,
follow [the documentation guide](WRITING.md) and use the
[page template](WRITING.md#page-template).

## Where it fits

You are here: **contributor change** → values/graph/metadata/retrievers/CLI →
tests + generated schema docs + package gate. See the
[architecture layers and invariants](architecture.md#design-decisions-that-change-behaviour)
and the [package map](overview.md#package-map).

## Try it

Run the full gate from the `vordb/` directory:

```bash
python _tools/check.py
```

Expected tail: Ruff check and format pass, mypy reports no errors, unittest
passes, `jscpd` reports no clones, the wheel builds, and workspace link checks
pass. The script uses the active Python environment; in this workspace the
prepared environment is `../envs/vordb/bin/python` or `vordb/.venv/bin/python`
depending on setup. Any non-zero exit stops the gate at the failing step.

## Add a record type

1. Subclass `Data` (or `SingleValue`/`Numeric`/`Text`) in your package or
   `vordb/data.py`. Declare `dataset` and `identity_fields`; set each identity
   attribute before calling `super().__init__()`.
2. Choose an identifier stable across corrections; never include the measured
   value in `identity_fields`. Rely on `hash_value` to detect content changes.
3. Add tests asserting a correction keeps `identity_key` and changes
   `hash_value`, and invalid/empty data raises `ValidationError`; follow
   [`tests/test_data.py`](../tests/test_data.py).
4. If the record has fixed properties or indexes, add them to
   `graph/schema.py` (`DATA_PROPERTIES` or a new vertex tuple) and ensure
   `SchemaManager.ensure()` remains idempotent. Dynamic payload columns need
   no DDL but check type/null handling in `canonical()`.
5. Check consumers: `GraphReader` only filters declared `DATA_NAMES`; raw
   parameterized queries can filter dynamic payload columns.

## Add a spatial entity or change an anchor

Implement `SpatialEntity` (`identity`, `denormalized`, `extra_properties`,
`centroid`, `geometry`), add stamping rules in `Data._spatial_stamps`, writing
branches in `GraphWriter._link_space` and batch writers, shared fragments in
`graph/cypher.py`, schema properties in `graph/schema.py`, and tests in
[`tests/test_space.py`](../tests/test_space.py),
[`tests/test_data.py`](../tests/test_data.py) and
[`tests/test_graph.py`](../tests/test_graph.py). Preserve point-before-link
ordering and unique natural keys.

## Change graph writes or schema

1. Edit the shared statement fragments in `graph/cypher.py`; do not fork a
   second Cypher key definition in a writer.
2. If schema changes, update `VERTEX_TYPES`, `EDGE_TYPES` (if needed),
   `UNIQUE_INDEXES`/`SECONDARY_INDEXES` and tests in
   [`tests/test_graph.py`](../tests/test_graph.py#L77). Remember ArcadeDB
   26.11.1 has no `CREATE PROPERTY ... IF NOT EXISTS`; `SchemaManager.ensure()`
   introspects `schema:types` and tolerates only already-exists connection
   errors.
3. Keep `ArcadeDBClient` setting `limit=-1` and all reads bounded with a
   positive `limit`; use bound `$params` for values and validate filter names
   against `DATA_NAMES`.
4. For asset anchor changes, test insert, unchanged skip, content change edge
   replacement and anchor-only change in
   [`tests/test_assets.py`](../tests/test_assets.py).

## Add or change metadata

1. Name tables in `metadata/tables.py` with `h3_cells`/`polity_h3`/`build_table`
   helpers and `qualified()` validation; never interpolate unvalidated SQL
   identifiers or string literals.
2. Download sources through `vordb.storage`, record SHA-256 and a
   `provenance.json` manifest (`metadata/naturalearth.py`,
   `metadata/unm49.py`), and inject `fetch=` in tests.
3. Build with `MetadataBuilder`: write `<table>__build`, validate non-empty,
   call `publish` (drop published, rename staging to **unqualified**
   destination), record in `metadata.builds`. Keep overlays in EPSG:4326 with
   Geography `ST_Intersection` → `ST_GeogToGeometry` → `ST_AreaSpheroid`;
   explode polities with `ST_Dump`; aggregate r00-r02 from r03; bucket r05/r06
   and graph edge reads with `xxhash64`.
4. Expose CLI wrappers in `metadata/commands.py` and `vordb.cli`; test with
   fake Spark in [`tests/test_metadata_build.py`](../tests/test_metadata_build.py)
   and [`tests/test_metadata_commands.py`](../tests/test_metadata_commands.py).

## Add a retriever method or schema

1. Add columns to `retrievers/schemas.py` with descriptions and nullability,
   using `panel_schema`/`neighbours_schema` for time-panelled results.
2. Implement the method on `BaseRetriever` subclass using `self.sql`/`self.read`
   and always return `self.checked(frame, schema)`. Validate codes/resolutions
   before SQL and interpolate only validated identifiers/escaped literals.
3. Add the docstring column table through `_tools/render_schema_docs.py`:
   from `vordb/` run `python _tools/render_schema_docs.py`; do not hand-edit
   generated tables. The docstring test fails on stale tables.
4. Keep validation eager (`lazy=False`). Spark Connect 4.1.4 silently accepts
   wrong columns in lazy mode.
5. Add SQL/panel tests in
   [`tests/test_metadata_retriever.py`](../tests/test_metadata_retriever.py)
   and schema tests for column descriptions.

## Add a CLI command or config field

- Config fields: update `Settings` defaults, `config._FIELD_NAMES`,
  `cli._FIELD_BY_COMMAND`/`_SETTING_HELP`, then tests in
  [`tests/test_config.py`](../tests/test_config.py) and
  [`tests/test_cli.py`](../tests/test_cli.py); keep atomic `0600` save and
  no environment variables.
- Commands: keep `cli.main` a thin dispatcher, put logic in the owning module
  with a testable function accepting injected clients/sessions, catch
  `VordbError` only at `main`, close owned Spark sessions in `finally`, and
  test output/exit paths with patched temp config/netrc paths.

## Documentation checks

- Follow [WRITING.md](WRITING.md): answer first, one action per numbered step,
  exact public names in headings, You-are-here text with accessible Mermaid
  diagrams (`accTitle` + `accDescr`) or a link to the shared
  [pipeline map](overview.md#where-it-fits), contract/errors/antipatterns/
  extension/tests sections.
- Every reference page must be reachable from [README](../README.md) and the
  [package map](overview.md#package-map), and return to a related page via
  `Next:`.
- Run every complete example unless labelled as requiring live services; run
  the offline examples from `vordb/` with the package importable. Check
  relative links with a local link check; the package gate runs the workspace
  `_tools/links.py` check automatically when that script is present.
- Check generated retriever docstring tables with
  `python _tools/render_schema_docs.py --check` from `vordb/`.
- Do not leave template prompts, stale claims or unlabelled unverified output.

## Package rules and gate

From [`AGENTS.md`](../AGENTS.md): Google-style docstrings and full type
annotations on production code; no new runtime dependency without vetting;
keep network clients/storage/Spark behind explicit interfaces; use the source
layout under `src/vordb/` and tests under `tests/`; do not weaken Ruff, mypy,
jscpd or hooks; duplication gate `jscpd` fails at threshold 0 with 10 lines/120
tokens; no per-file ignores for clones.

`python _tools/check.py` runs Ruff check/format, strict mypy on `src`, `tests`
and `_tools`, unittest discovery, jscpd, wheel build and workspace link checks.
Run it before every commit; add focused tests for new non-trivial logic.

Next: pick a module from the [package map](overview.md#package-map) or read
[WRITING.md](WRITING.md) before editing docs.
