# VORDB documentation

Start reading at the [package README](../README.md). Every page below is
reachable from that README and maps back to the [package map](overview.md#package-map)
or a `Next:` link.

## Guides and explanation

- [Getting started](getting-started.md): setup, login, connect, space, time,
  Data, save/read and metadata with working code snippets.
- [Metadata retrievers](metadata-retrievers.md): static tables, time panels,
  full-domain panels, one-polity panels, neighbours and BaseRetriever
  extension with working code snippets.
- [Package overview](overview.md): purpose, data-flow map, module map, offline vs
  live services, global contracts.
- [Architecture](architecture.md): layers, write path, spatial model, graph
  schema, metadata publication rules, rejected alternatives, extension points.
- [Contributor guide](guide-contributing.md): how to extend records, space,
  graph, metadata, retrievers, CLI and run the package gate.
- [Documentation guide](WRITING.md): Diátaxis page types, page template,
  accessible Mermaid rules, worked example and review checks.

## Reference pages

- [Data](reference/data.md) · [Space](reference/space.md) ·
  [Time](reference/time.md) · [Hashing](reference/hashing.md) ·
  [Policies](reference/policies.md) · [Errors](reference/errors.md)
- [Config](reference/config.md) · [Auth](reference/auth.md) ·
  [Storage](reference/storage.md) · [Runtime](reference/runtime.md) ·
  [Progress](reference/progress.md) · [Assets](reference/assets.md)
- [Graph client](reference/graph-client.md) ·
  [Graph schema](reference/graph-schema.md) ·
  [Cypher fragments](reference/graph-cypher.md) ·
  [Graph writes](reference/graph-writes.md) ·
  [Graph reads](reference/graph-reads.md) ·
  [Graph ingest](reference/graph-ingest.md)
- [Metadata tables](reference/metadata-tables.md) ·
  [Metadata sources](reference/metadata-sources.md) ·
  [Metadata build](reference/metadata-build.md) ·
  [Metadata commands](reference/metadata-commands.md) ·
  [Metadata upload](reference/metadata-upload.md) ·
  [Metadata index](reference/metadata-index.md)
- [Retriever base](reference/retrievers-base.md) ·
  [Metadata retriever](reference/metadata-retriever.md) ·
  [Retriever schemas](reference/retriever-schemas.md) ·
  [CLI](reference/cli.md)

## Rules

- Write or review docs with the [documentation guide](WRITING.md) and
  [package rules](../AGENTS.md).
- Keep the public name in the heading, a "You are here" placement, verified
  examples, contract/errors/anti-patterns/extension/tests coverage, and a
  `Next:` link on every reference page.
- When a retriever schema changes, run
  `python _tools/render_schema_docs.py` from `vordb/` instead of hand-editing
  column tables.
