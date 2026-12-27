# Architecture: layers, graph schema and publication rules

`vordb` separates pure value validation from network I/O, and keeps one graph
schema and one metadata publication sequence. Read this page before changing a
shared invariant, a write path or an Iceberg table.

## Where it fits

You are here: **architecture overview** → choose the module page for the layer
you are changing. The end-to-end data-flow diagram is on the
[package overview](overview.md#where-it-fits).

## Layers

| Layer | Modules | Responsibility | Must not do |
| --- | --- | --- | --- |
| Values | `data`, `space`, `time`, `hashing`, `policies`, `errors` | Validate records, derive identity/hash/stamps, normalize coordinates and time | Open sockets or start Spark |
| Configuration and transport | `config`, `auth`, `storage` | Read settings, read/write netrc credentials, stream objects | Know about graph classes or metadata schemas |
| Graph persistence | `graph.client`, `graph.schema`, `graph.cypher`, `graph.writer`, `graph.reader`, `graph.ingest`, `graph.asset_writer` | Execute ArcadeDB HTTP statements, declare schema, write/read vertices and edges | Call Spark for `GraphWriter` reads/writes; embed credentials |
| Metadata persistence | `metadata.tables`, `metadata.naturalearth`, `metadata.unm49`, `metadata.upload`, `metadata.build`, `metadata.commands` | Download sources, upload to RustFS, publish Iceberg tables | Read ArcadeDB directly |
| Retrieval and orchestration | `metadata.index`, `retrievers.base`, `retrievers.metadata`, `retrievers.schemas`, `runtime`, `assets`, `cli`, `progress` | Open runtime sessions, resolve polities/cells, build time panels, expose CLI commands | Bypass the persistence wrappers |

Dependencies point downward: values have no I/O imports; graph and metadata
modules import values; `runtime` and `cli` compose graph and metadata modules.
`retrievers.metadata` imports `metadata.tables`; `metadata/__init__.py` resolves
`MetadataRetriever` lazily to avoid an import cycle.

## Write path for one record

You are here: **record write path** → see
[Graph writes](reference/graph-writes.md) and [Graph client](reference/graph-client.md).

```mermaid
flowchart LR
    accTitle: One Data record write path
    accDescr: The caller constructs a Data record. GraphWriter classifies it by identity key and content hash. New or changed records are upserted; identical records skip without a write. For a Point, Priogrid or H3 anchor, GraphWriter upserts the point before merging its containment edges, then links the Data where edge. For a Polity anchor it upserts the Polity and links where. ArcadeDBClient sends each statement over HTTP.
    Caller["Caller builds Data"] -->|validate, identity_key, hash_value, stamps| Record["Data record"]
    Record -->|Vordb.save or save_many| Here["You are here: GraphWriter.save"]
    Here -->|read hash by identity_key| Classify{"New, changed or same?"}
    Classify -->|same key and hash| Skip["Return skipped: no write"]
    Classify -->|new or changed| Upsert["MERGE Data with SET props"]
    Upsert -->|space is Polity| Polity["MERGE Polity"]
    Upsert -->|space is Point, Priogrid or H3| Anchor["MERGE Point, Priogrid and H3Cell"]
    Polity --> Link["MERGE Data where edge"]
    Anchor --> Cells["MERGE Point located_in edges to Priogrid and H3 0-6"]
    Cells --> Link
    Link -->|HTTP POST /command| DB[(ArcadeDB)]
    Upsert -->|HTTP POST /command| DB
```

1. `Data.__init__` validates dataset and payload, computes spatial stamps,
   `identity_key` and `hash_value`. Subclasses set identity attributes before
   calling `super().__init__()`.
2. `GraphWriter.save` reads the existing `hash_value` by `identity_key`.
3. An unknown key inserts; a known key with a different hash updates in place;
   a matching hash returns `skipped`. A changed record is still upserted with
   `MERGE`, and its space links are merged again (`Point` containment edges use
   `MERGE`; the current `GraphWriter` does not delete the old `where` edge).
4. `GraphWriter` upserts the `Point` before linking it to `Priogrid` and
   `H3Cell`. Linking first matches no point on a new coordinate and silently
   drops all eight `located_in` edges.
5. Binary values are rejected by the JSON writer: `ImageData` exists as a
   record type, but `GraphWriter` raises `IngestError` for `bytes` until an
   explicit encoder is added.

`vordb-io` batches source rows through `vordb_io.writer.BatchWriter` rather than
`GraphWriter.save_many`; it shares the same ArcadeDB statement surface and
spatial model. For a batch writer, a failed command after the `Data` upsert can
leave a vertex without its `where` edge; its re-run path checks skipped records
and re-links missing anchors. Check the separate `vordb-io` docs for that
package.

## Spatial model

- **Point** — `(lat, lon)` rounded to 6 decimals, latitude `-90..90`, longitude
  `-180..180`. `Data.__init__` stamps `lat`, `lon`, `priogrid_gid` and
  `h3_r00`..`h3_r06` from the point or the cell centroid.
- **Priogrid** — 720 columns by 360 rows of 0.5°, `gid = (row - 1) * 720 + col`,
  one-based from the south-west corner (`1..259,200`). No metadata lookup is
  needed to construct or locate a cell.
- **H3** — resolutions 0-6 are independent; there is no parent chain or
  cross-resolution edge. `data_property` is `h3_rNN`; `h3_index` is the integer
  stored on graph vertices, `cell` is the hexadecimal string from `h3`.
- **Polity** — keyed by Natural Earth `adm0_a3`. Constructing from `adm0_a3`
  needs no I/O; resolving `iso_a2`, `iso_a3`, `un_m49` or `name` uses a
  `SpatialLookup` (default: process-wide `MetadataIndex`).
- **Stamps** — Polity records stamp `adm0_a3`; Point, Priogrid and H3 records
  stamp coordinates and both grid systems. `source_grid` records a Priogrid/H3
  origin but is excluded from `hash_value` as provenance.

## Graph schema

`vordb.graph.schema.statements()` is the single schema declaration. Run
`SchemaManager.ensure()` (or `vordb schema ensure`) before writes; it skips
properties reported by `SELECT FROM schema:types` because ArcadeDB 26.11.1 has no
`CREATE PROPERTY ... IF NOT EXISTS` and an existing-property refusal can drop
the HTTP connection. Concurrent "already exists" errors are tolerated.

| Vertex | Key | Notes |
| --- | --- | --- |
| `Data` | `identity_key` unique | Payload columns are dynamic; fixed properties cover spatial stamps, time, provenance and governance |
| `SpatialAsset` | `identity_key` unique | Asset catalog record with bbox, payload metadata, optional WKT geometry and anchor hash |
| `Point` | `(lat, lon)` unique | Point anchor |
| `Priogrid` | `gid` unique | Cell row, column, resolution, centroid and WKT |
| `H3Cell` | `h3_index` unique | Resolution, centroid and WKT |
| `Polity` | `adm0_a3` unique | Name, identifiers and neighbour summary |

Edges are only `where` (`Data` → its own Point/Polity/Priogrid/H3Cell anchor)
and `located_in` (Point → Priogrid/H3Cell; Polity → Priogrid/H3Cell;
SpatialAsset → Polity/Priogrid/H3Cell). Unique indexes cover the keys above;
secondary indexes cover `Data.hash_value`, `Data.priogrid_gid`, `Data.month_id`,
`SpatialAsset.asset_id` and `SpatialAsset.sha256`. The full property tuples are
in [`graph/schema.py`](../src/vordb/graph/schema.py) and on the
[Graph schema reference](reference/graph-schema.md).

## Asset path

`SpatialAsset` is a catalog vertex, not an observation. `AssetWriter` compares
both `hash_value` and `anchor_hash`; it deletes only the asset's own
`located_in` edges and recreates them when content or anchors changed. It never
deletes shared spatial vertices. Anchors carry `share`, `is_dominant`,
`overlap_area_km2`, `match`, `approximate` and, for H3, `resolution`.
See [Assets](reference/assets.md).

## Metadata path and Iceberg tables

1. `NaturalEarthSource.download` and `vordb.metadata.unm49.download` fetch a
   source, compute its SHA-256, unpack/parse it and write `provenance.json`.
2. `Uploader` copies files to RustFS under the configured bucket so Spark
   Connect can read an `s3a://` path. Local paths only work if Spark shares the
   filesystem namespace.
3. `MetadataBuilder` writes a `<table>__build` staging table, validates at least
   one row, then `DROP TABLE` on the published name and
   `ALTER TABLE ... RENAME TO <unqualified table>`; RustFS rejects staged table
   replacement and the REST catalog treats a catalog-qualified rename
   destination as part of the namespace. The build is recorded in
   `metadata.builds`.

| Table | Grain | Key facts |
| --- | --- | --- |
| `metadata.polities` | One row per Natural Earth admin-0 feature | Repaired geometry, bbox, geodesic `area_km2`, source version and checksum |
| `metadata.polity_neighbours` | One row per adjacent polity pair | Shared border length from `ST_LengthSpheroid` on boundaries |
| `metadata.un_m49` | One row per UN M49 country/area | Parsed from the downloaded English overview table |
| `metadata.polity_priogrid` | One row per polity-priogrid overlap | Clipped area share; every cell kept with a dominant polity when assigned |
| `metadata.polity_h3_r00`..`r06` | One row per polity-H3 overlap or full-domain row | `share`, `overlap_area_km2`, `is_dominant` |
| `metadata.h3_cells_r00`..`r06` | One row per H3 cell at the resolution | Full-domain membership table |
| `metadata.builds` | One row per published build | `kind`, `resolution`, `run_id`, `row_count`, `built_at` |

Spatial overlay stays in `EPSG:4326`. Overlaps are intersected as Sedona
Geography (`ST_GeomToGeography` → `ST_Intersection` → `ST_GeogToGeometry`) and
measured with `ST_AreaSpheroid`; planar intersection joins antimeridian
vertices the wrong way. Polities are exploded with `ST_Dump` into simple parts
before Geography intersection because Sedona 1.9.1 S2 intersection can fail on
multi-component countries. H3 r00-r02 aggregate r03 child overlaps through a
parent map because S2 intersection also fails on coarse H3 cells. r05/r06 keep
exact shares in bounded buckets keyed by `pmod(xxhash64(h3_index), buckets)` so
a single Spark action stays under `spark.driver.maxResultSize` and does not
collapse related H3 indexes into one bucket. `build_h3(..., overlap=False)` is
the membership-only path.

Graph pre-population follows the same keys: `GraphIngester` copies polities and
their neighbour summary, generates Priogrid arithmetically, reads H3 geometry
from Iceberg through Sedona (`ST_H3ToGeom`) in buckets, and replaces dominant
polity-cell edges only (delete then `CREATE` in batches; edge rows carry
`share`, `is_dominant`, `overlap_area_km2`, `resolution`). It requires Polity
vertices first and reports a command hint when a source table is missing or
empty. See [Graph ingest](reference/graph-ingest.md).

## Design decisions that change behaviour

| Decision | Alternative rejected | Why it matters |
| --- | --- | --- |
| ArcadeDB HTTP routes with `limit=-1` | Rely on the server default 20,000-row cap | Raw and panel reads would silently truncate |
| Schema introspection before DDL | Sending every `CREATE PROPERTY` each start | Existing-property errors drop the HTTP connection in ArcadeDB 26.11.1 |
| Read every stored row but never delete absent keys | Diff deletes on re-ingest | A source release may omit rows temporarily; changed rows update in place |
| Pinned `spark.sedona.join.autoBroadcastJoinThreshold=-1` | Sedona broadcast spatial join | Fails on Spark 4.1.4 with `IllegalAccessError` in `IndexSerde`; shuffled range join is supported |
| Geography overlay with r03 aggregation and polar Python fill | Planar overlay or tiled Spark polar union | Correct antimeridian/pole geometry and avoids driver restart |
| Pandera `lazy=False` validation | `lazy=True` | Spark Connect 4.1.4 silently accepts missing or mistyped columns in lazy mode |
| Mode `0600` netrc and owner check | Env vars or config file secrets | Prevents credential leakage and rejects group/other-readable files |

## What to avoid

- Do not put `value` in `identity_fields`; a correction would insert a second
  record instead of updating the first.
- Do not link `located_in` before the `Point` exists; the `MATCH` silently drops
  the edge.
- Do not add time vertices or cross-resolution H3 edges; queries rely on
  denormalized time and independent resolution tables.
- Do not treat `SpatialAsset` as a `Data` observation or add spatial anchors in
  its constructor; anchors are computed and written separately.
- Do not use planar geometry or a planar antimeridian split for metadata
  overlay; keep the Geography round-trip and `ST_AreaSpheroid` basis.
- Do not switch Pandera validation to lazy mode or remove the Sedona join pin.

## Extend or change it

- Add a new spatial entity: implement `SpatialEntity` methods (`identity`,
  `denormalized`, `extra_properties`, `centroid`, `geometry`), add stamps in
  `Data._spatial_stamps`, extend `space` tests.
- Add a new graph vertex or edge: add the declaration to `VERTEX_TYPES` or
  `EDGE_TYPES` and the indexes to `UNIQUE_INDEXES`/`SECONDARY_INDEXES`, then
  update the schema tests.
- Add a new metadata table: add the name and helper in `metadata/tables.py`, a
  builder method using staging + `publish`, update `metadata/builds`, and add a
  retriever schema and method if callers read it.
- Change a retriever result: update `retrievers/schemas.py` and run
  `python _tools/render_schema_docs.py` from `vordb/`; the docstring-table test
  fails when a schema table is stale.

Run the package gate before committing: `python _tools/check.py` from `vordb/`.
It runs Ruff, mypy, the unittest suite, `jscpd`, wheel build and workspace link
checks. Key regression files are
[`test_graph.py`](../tests/test_graph.py),
[`test_graph_ingest.py`](../tests/test_graph_ingest.py),
[`test_metadata_build.py`](../tests/test_metadata_build.py),
[`test_metadata_index.py`](../tests/test_metadata_index.py) and
[`test_metadata_retriever.py`](../tests/test_metadata_retriever.py).

Next: read the [Data reference](reference/data.md) or the
[contributor guide](guide-contributing.md).
