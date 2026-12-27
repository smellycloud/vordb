# `vordb`: spatiotemporal records, graph writes and Iceberg metadata

Use `vordb` to validate one observation, give it a stable identity and content
hash, store it and its spatial anchor in ArcadeDB, or read spatial metadata from
Iceberg through Spark Connect. The package is the shared core for the local VORDB
stack; `vordb-io` builds source ingest on top of it.

## Where it fits

You are here: **vordb package** → callers, vordb-io and docs snippets consume
records, readers and metadata.

The diagram shows data flow. Solid arrows carry values; the dashed arrow means a
stored graph edge. `MetadataBuilder` publishes Iceberg tables; `GraphIngester`
copies those tables into ArcadeDB vertices and edges; `AssetWriter` adds the
asset catalog path.

```mermaid
flowchart TD
    accTitle: VORDB data flow
    accDescr: Callers and vordb-io build Data records and save them through vordb to ArcadeDB. Natural Earth and UN M49 sources upload to RustFS and are built into Iceberg metadata through Spark Connect. GraphIngester copies metadata into ArcadeDB, AssetWriter adds asset anchors, and scripts, docs snippets and vordb-io read graph and metadata results.
    Source["External source row or caller value"] -->|construct and validate| Here["You are here: vordb package"]
    Here -->|Vordb.save, GraphWriter or BatchWriter| Arcade[(ArcadeDB)]
    Here -->|Vordb.query, GraphReader or panels| Arcade
    Here -->|AssetWriter| Asset["SpatialAsset with located_in anchors"]
    Asset -->|stored in| Arcade
    NaturalEarth["Natural Earth / UN M49 download"] -->|Uploader to s3a://| RustFS[(RustFS)]
    RustFS -->|Spark Connect reads| Builder["MetadataBuilder"]
    Builder -->|staging __build then publish| Iceberg[(Iceberg metadata tables)]
    Iceberg -->|GraphIngester| Arcade
    Iceberg -->|MetadataIndex / MetadataRetriever| Consumer["Scripts, docs snippets and vordb-io"]
    Arcade -->|queries and panels| Consumer
    Arcade -.->|where and located_in edges| Space["Point / Priogrid / H3Cell / Polity"]
```

The key relationship: a `Data` record never stores space as nested JSON. It
denormalizes spatial stamps onto the vertex and links its anchor with a `where`
edge; a `Point` links to one `Priogrid` and seven `H3Cell` levels through
`located_in`. Time properties are stored on `Data`; there is no time vertex.

## What works where

| Capability | Needs live services? | Entry point |
| --- | --- | --- |
| Build and validate records, space, time, hashes and policies | No | [`Data`](reference/data.md), [`Space`](reference/space.md), [`Time`](reference/time.md), [`hashing`](reference/hashing.md) |
| Read or write `~/vordb/config.toml` | No | [`Settings`](reference/config.md), [`vordb config`](reference/cli.md) |
| Read or write credentials in `~/.netrc` | No | [`auth`](reference/auth.md) |
| Stream HTTP or S3 objects | Remote endpoint only | [`storage`](reference/storage.md) |
| Save and query records | ArcadeDB | [`Vordb`](reference/runtime.md), [`GraphWriter`](reference/graph-writes.md), [`GraphReader`](reference/graph-reads.md) |
| Build or read metadata tables | Spark Connect and Iceberg | [`MetadataBuilder`](reference/metadata-build.md), [`MetadataIndex`](reference/metadata-index.md), [`MetadataRetriever`](reference/metadata-retriever.md) |
| Copy metadata into the graph | Spark Connect and ArcadeDB | [`GraphIngester`](reference/graph-ingest.md) |

## Try it offline

Run from the `vordb/` package root with the package importable
(`PYTHONPATH=src` or an editable install). This example constructs one record
and shows why a correction keeps the same key.

```python
from vordb import Data


class Reading(Data):
    dataset = "demo_readings"
    identity_fields = ("reading_id",)

    def __init__(self, reading_id: int, value: float) -> None:
        self.reading_id = reading_id
        super().__init__({"reading_id": reading_id, "value": value})


original = Reading(7, 12.0)
corrected = Reading(7, 14.0)
print(original.identity_key)
print(original.hash_value == corrected.hash_value)
```

Expected output:

```text
{"dataset":"demo_readings","key":{"reading_id":7}}
False
```

The second line is `False` because the value changed while the identity key
stayed the same. Read the full walkthrough in
[`Data.identity()`](WRITING.md#worked-example).

## Package map

Every module has a reference page. Start with the module that owns the name you
are looking for.

| Module | What it owns | Reference |
| --- | --- | --- |
| `vordb.data` | `Data`, provenance, governance and typed value records | [Data](reference/data.md) |
| `vordb.space` | `Point`, `Priogrid`, `H3`, `Polity`, `SpatialEntity` | [Space](reference/space.md) |
| `vordb.time` | `Time` anchors and offset ids | [Time](reference/time.md) |
| `vordb.hashing` | Canonical serialization, identity keys and SHA-256 hashes | [Hashing](reference/hashing.md) |
| `vordb.policies` | Licence, access, usage, sensitivity and retention enums | [Policies](reference/policies.md) |
| `vordb.errors` | `VordbError` hierarchy | [Errors](reference/errors.md) |
| `vordb.config` | `Settings` in `~/vordb/config.toml` | [Config](reference/config.md) |
| `vordb.auth` | `login`, `login_hosts`, `credentials`, `host_from_url` | [Auth](reference/auth.md) |
| `vordb.storage` | obstore HTTP/S3 helpers with byte bars | [Storage](reference/storage.md) |
| `vordb.runtime` and `vordb.context` | `Vordb`, `connect`, `ContextClosable` | [Runtime](reference/runtime.md) |
| `vordb.assets` and `vordb.graph.asset_writer` | `SpatialAsset`, `AssetAnchor`, `AssetWriter` | [Assets](reference/assets.md) |
| `vordb.graph.client` | `ArcadeDBClient`, `GraphExecutor`, `QueryResult` | [Graph client](reference/graph-client.md) |
| `vordb.graph.schema` | Schema declarations and `SchemaManager` | [Graph schema](reference/graph-schema.md) |
| `vordb.graph.cypher` | Shared Cypher write fragments | [Cypher fragments](reference/graph-cypher.md) |
| `vordb.graph.writer` | `GraphWriter`, `IngestReport` | [Graph writes](reference/graph-writes.md) |
| `vordb.graph.reader` | `GraphReader` bounded reads | [Graph reads](reference/graph-reads.md) |
| `vordb.graph.ingest` | `GraphIngester` spatial pre-population | [Graph ingest](reference/graph-ingest.md) |
| `vordb.metadata.tables` | Iceberg table names and identifier validation | [Metadata tables](reference/metadata-tables.md) |
| `vordb.metadata.naturalearth`, `vordb.metadata.unm49` | Source downloads, checksums and manifests | [Metadata sources](reference/metadata-sources.md) |
| `vordb.metadata.build` | Iceberg metadata builds and publication | [Metadata build](reference/metadata-build.md) |
| `vordb.metadata.commands` | `vordb metadata` operations | [Metadata commands](reference/metadata-commands.md) |
| `vordb.metadata.upload` | `Uploader`, `s3_uri` | [Metadata upload](reference/metadata-upload.md) |
| `vordb.metadata.index` | Lazy polity lookup and cell membership | [Metadata index](reference/metadata-index.md) |
| `vordb.retrievers.base` | `BaseRetriever` and time panels | [Retriever base](reference/retrievers-base.md) |
| `vordb.retrievers.metadata` | `MetadataRetriever` DataFrames | [Metadata retriever](reference/metadata-retriever.md) |
| `vordb.retrievers.schemas` | Pandera schemas and `schema_doc` | [Retriever schemas](reference/retriever-schemas.md) |
| `vordb.progress` | `spinner` for blocking calls | [Progress](reference/progress.md) |
| `vordb.cli`, `vordb.__main__` | The `vordb` command line | [CLI](reference/cli.md) |

The package exports its supported public surface from
[`src/vordb/__init__.py`](../src/vordb/__init__.py). A name not exported there
can still be public in its module (for example `MetadataBuilder` or `Uploader`)
and has a module reference page.

## Public exports

`vordb.__init__.__all__` is the supported top-level import surface. Every name
has a contract page:

| Exported names | Owning reference |
| --- | --- |
| `Data`, `Provenance`, `Governance`, `SingleValue`, `Numeric`, `Text`, `ImageData` | [Data](reference/data.md) |
| `SpatialEntity`, `SpatialLookup`, `Point`, `Priogrid`, `H3`, `Polity` | [Space](reference/space.md) |
| `Time` | [Time](reference/time.md) |
| `Settings` | [Config](reference/config.md) |
| `login`, `credentials` | [Auth](reference/auth.md) |
| `Vordb`, `connect` | [Runtime](reference/runtime.md) |
| `SpatialAsset`, `AssetAnchor`, `AssetWriteCounts`, `AssetWriter` | [Assets](reference/assets.md) |
| `ArcadeDBClient`, `GraphExecutor`, `QueryResult` | [Graph client](reference/graph-client.md) |
| `SchemaManager` | [Graph schema](reference/graph-schema.md) |
| `GraphWriter`, `IngestReport` | [Graph writes](reference/graph-writes.md) |
| `GraphReader` | [Graph reads](reference/graph-reads.md) |
| `GraphIngester`, `IngestResult` | [Graph ingest](reference/graph-ingest.md) |
| `MetadataIndex`, `default_index` | [Metadata index](reference/metadata-index.md) |
| `BaseRetriever`, `MetadataRetriever` | [Retriever base](reference/retrievers-base.md), [Metadata retriever](reference/metadata-retriever.md) |
| `spinner` | [Progress](reference/progress.md) |
| `VordbError`, `ValidationError`, `AuthenticationError`, `IngestError`, `ConnectionError` | [Errors](reference/errors.md) |

`__version__` is the package version string (`0.1.0`), printed by
`vordb version`. Names not in `__all__` but public in a module (for example
`MetadataBuilder`, `Uploader`, `publish`, `parse_resolutions`) are documented
on their module pages linked in the [package map](#package-map).

## Contracts that hold everywhere

- **Identity is not content.** `identity_key` uses the dataset and declared
  identity fields (or space and time); `hash_value` fingerprints content. A
  correction keeps the key and changes the hash.
- **No time vertices.** `Time` values are denormalized onto `Data`.
- **Spatial truth is derived once.** `Data` stores stamps and a `where` edge;
  `Point` anchors carry `located_in` edges to `Priogrid` and H3 levels 0-6.
- **Re-runs are safe.** An identical record skips, a changed record updates in
  place and replaces its own `where` edge; absent rows are not deleted.
- **No environment variables.** Non-secret settings live in
  `~/vordb/config.toml`; credentials live in `~/.netrc` with mode `0600`.
- **Strict boundaries.** ArcadeDB and Spark are reached through their client
  wrappers; object transfers go through `vordb.storage`.
- **Metadata publication is staged.** Build into `<table>__build`, verify it is
  non-empty, drop the published table and rename the staging table using an
  unqualified destination.

## Next

Read [Architecture](architecture.md) for the layers, schema and design
trade-offs, or go straight to the [Data reference](reference/data.md).
