# VORDB Python client

Use `vordb` to describe an observation in space and time, save it to ArcadeDB,
or read spatial metadata from Iceberg through Spark Connect.

| I want to… | Start here |
| --- | --- |
| Set up my first session | [Getting started: setup, login, space and time](docs/getting-started.md) |
| See how a correction keeps the same record key | [Try `Data.identity()` offline](docs/WRITING.md#worked-example) |
| Query grids, polities or time panels | [Metadata retrievers: lazy DataFrames and time panels](docs/metadata-retrievers.md) |
| Understand the pipeline and package layout | [Package overview](docs/overview.md) |
| Trace a public API into the code | [Public exports](src/vordb/__init__.py), [runtime](docs/reference/runtime.md) and [tests](tests/) |
| Contribute or extend the package | [Contributor guide](docs/guide-contributing.md) |
| Contribute documentation | [Writing guide and page template](docs/WRITING.md) |

## Documentation map

Start with the [package overview](docs/overview.md) for the end-to-end data-flow
diagram and module map, then [Architecture](docs/architecture.md) for layers,
graph schema and publication rules. The [getting started walkthrough](docs/getting-started.md)
and [metadata retrievers guide](docs/metadata-retrievers.md) contain the
complete working code snippets. Every reference page has a `Where it fits`
line, runnable offline examples, contract details, anti-patterns, extension
points and the tests that protect it. The routing file for docs work is
[docs/CONTEXT.md](docs/CONTEXT.md).

### Core records and values

- [Data: `Data`, provenance, governance and payload types](docs/reference/data.md)
- [Space: `Point`, `Priogrid`, `H3`, `Polity` and `SpatialLookup`](docs/reference/space.md)
- [Time: `Time` anchors and 1980-epoch ids](docs/reference/time.md)
- [Hashing: canonical values, identity keys and hashes](docs/reference/hashing.md)
- [Policies: governance enums](docs/reference/policies.md)
- [Errors: `VordbError` hierarchy](docs/reference/errors.md)

### Runtime, configuration and I/O

- [Config: `Settings` in `~/vordb/config.toml`](docs/reference/config.md)
- [Auth: credentials from `~/.netrc`](docs/reference/auth.md)
- [Storage: obstore HTTP/S3 streaming](docs/reference/storage.md)
- [Runtime: `Vordb`, `connect`, `ContextClosable`](docs/reference/runtime.md)
- [Progress: elapsed-time spinner](docs/reference/progress.md)
- [Assets: `SpatialAsset` and `AssetWriter`](docs/reference/assets.md)

### Graph (ArcadeDB)

- [Graph client: `ArcadeDBClient`, `GraphExecutor`, `QueryResult`](docs/reference/graph-client.md)
- [Graph schema: `SchemaManager`, declarations and indexes](docs/reference/graph-schema.md)
- [Cypher fragments: shared write statements](docs/reference/graph-cypher.md)
- [Graph writes: `GraphWriter` and `IngestReport`](docs/reference/graph-writes.md)
- [Graph reads: bounded `GraphReader`](docs/reference/graph-reads.md)
- [Graph ingest: `GraphIngester` spatial pre-population](docs/reference/graph-ingest.md)

### Metadata (Iceberg and Spark)

- [Metadata tables: names and identifier checks](docs/reference/metadata-tables.md)
- [Metadata sources: Natural Earth and UN M49 downloads](docs/reference/metadata-sources.md)
- [Metadata build: `MetadataBuilder`, `publish` and SQL rules](docs/reference/metadata-build.md)
- [Metadata commands: `vordb metadata` operations](docs/reference/metadata-commands.md)
- [Metadata upload: `Uploader` and `s3a://` URIs](docs/reference/metadata-upload.md)
- [Metadata index: lazy polity lookup and cell membership](docs/reference/metadata-index.md)

### Retrievers and command line

- [Retriever base: `BaseRetriever` and time panels](docs/reference/retrievers-base.md)
- [Metadata retriever: `MetadataRetriever` DataFrames](docs/reference/metadata-retriever.md)
- [Retriever schemas: Pandera schemas and generated column tables](docs/reference/retriever-schemas.md)
- [CLI: `vordb` command line and `python -m vordb`](docs/reference/cli.md)
