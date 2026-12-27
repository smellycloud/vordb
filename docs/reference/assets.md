# `vordb.assets`: `SpatialAsset` and `AssetWriter` catalog records

Use `SpatialAsset` for a dataset release or object payload addressed by a
bounding box, not for one observation. `AssetWriter` stores the asset vertex
and its `located_in` anchors to `Polity`, `Priogrid` and `H3Cell`, replacing
only the asset's own edges when content or anchors change.

## Where it fits

You are here: release/object metadata and computed anchor list →
**`SpatialAsset` + `AssetAnchor`** → `AssetWriter.save_batch` → ArcadeDB
`SpatialAsset` and shared spatial vertices. See the
[package overview](../overview.md#where-it-fits); anchor computing and source
ingest run in `vordb-io` (for example OSM footprints).

Callers: `vordb-io` source extractors call `AssetWriter.save_many`; asset tests
and callers construct `SpatialAsset`. `SpatialAsset` subclasses `Data` and
inherits `identity_key`, `hash_value`, provenance and governance behavior.
Tests: [`tests/test_assets.py`](../../tests/test_assets.py) covers bbox/hash
rules, anchor validation and writer insert/update/skip/edge replacement.

## Try it

Offline construction and validation:

```python
from vordb import SpatialAsset
from vordb.graph.asset_writer import AssetAnchor

asset = SpatialAsset(
    asset_id="osm-de-2026-12-01",
    bbox=(5.8, 47.2, 15.1, 55.1),
    data={"uri": "s3a://vordb/io/osm/de/germany.osm.pbf", "format": "osm.pbf"},
)
print(asset.identity())
print(asset.bbox)
print(asset.to_properties()["min_lon"], asset.to_properties()["max_lat"])

anchor = AssetAnchor("h3", 456, resolution=6, share=0.5)
print(anchor.kind, anchor.resolution, anchor.share)
try:
    AssetAnchor("h3", 456)
except Exception as exc:
    print(type(exc).__name__, exc)
```

Expected output:

```text
{'asset_id': 'osm-de-2026-12-01'}
(5.8, 47.2, 15.1, 55.1)
5.8 55.1
h3 6 0.5
ValidationError H3 anchors need a resolution
```

`SpatialAsset` needs no database. Writing it with `AssetWriter` needs ArcadeDB
and schema; call shape:

```python
from vordb import AssetAnchor, AssetWriter, Vordb

with Vordb.connect() as runtime:
    runtime.ensure_schema()
    counts = AssetWriter(runtime.client).save_batch([(asset, [anchor])])
print(counts.inserted, counts.skipped, counts.anchors)
```

Do not run `.counts` against production data in examples; the first insert
writes one `SpatialAsset` vertex and its anchor edges, and a repeat with the
same asset and anchors returns `skipped` without writing.

## Contract

### `SpatialAsset`

```python
SpatialAsset(
    *,
    asset_id: str,
    bbox: Sequence[float],
    data: Mapping[str, Any],
    time: Time | None = None,
    provenance: Provenance | None = None,
    governance: Governance | None = None,
)
```

- `dataset = "spatial_asset"`, `identity_fields = ("asset_id",)`, vertex label
  `SpatialAsset`.
- `asset_id` is stripped and must be non-empty; it is the identity key content.
- `bbox` must have four numbers `(min_lon, min_lat, max_lon, max_lat)` in WGS84
  with `min_lon <= max_lon` within `-180..180` and `min_lat <= max_lat` within
  `-90..90`; invalid length, non-numbers or ranges raise `ValidationError`.
- `bbox` is stored as a tuple attribute and its values are merged into the
  record payload as `asset_id`, `min_lon`, `min_lat`, `max_lon`, `max_lat`.
- `data` carries payload metadata such as `uri`, `format`, `sha256`,
  `size_bytes`, `feature_count`, `version`; supplied keys can be arbitrary
  (declared `SpatialAsset` properties list common ones). `geometry`, when
  present, must be WKT text or `ValidationError`.
- `space` is always `None`: the constructor does not accept anchors or compute
  geometry intersections. Time, provenance and governance are optional as on
  `Data`.
- `hash_value` covers the payload plus bbox and time properties (not
  provenance/governance), so changing `feature_count` changes the hash while
  the identity key stays the same.

### `AssetAnchor`

Frozen dataclass describing one edge target:

| Field | Default | Contract |
| --- | --- | --- |
| `kind` | required | `"polity"`, `"priogrid"` or `"h3"`; anything else raises `ValidationError` |
| `key` | required | `str` or `int` identifying the target (`adm0_a3`, `gid`, `h3_index`) |
| `share` | `1.0` | float `0.0..1.0`; out of range raises `ValidationError` |
| `is_dominant` | `False` | bool edge property |
| `overlap_area_km2` | `None` | optional float area |
| `resolution` | `None` | required for H3, must be `0..6`; forbidden for polity/priogrid (`ValidationError`) |
| `match` | `"geometry"` | `"bbox"` or `"geometry"`; anything else raises `ValidationError` |
| `approximate` | `False` | bool edge property |

`AssetAnchor` validates shape and kinds only; it does not check that the key
exists in metadata. `AssetWriter` receives anchors from the caller and creates
missing shared spatial vertices; it does not verify a polity code against
`metadata.polities`.

### `AssetWriteCounts`

Mutable dataclass with `inserted`, `updated`, `skipped`, `failed`, `anchors`
(default 0). `add(other)` adds the five counters field by field. `AssetWriter`
returns counts per batch; exceptions propagate rather than incrementing
`failed`.

### `AssetWriter(client, *, batch_size=5_000)`

Constructor rejects `batch_size < 1` with `ValidationError`.

- `save_many(assets) -> AssetWriteCounts`: consumes `(SpatialAsset,
  Sequence[AssetAnchor])` pairs, writes in batches of `batch_size`, sums counts.
- `save_batch(batch) -> AssetWriteCounts`: rejects duplicate asset identity keys
  in one batch with `ValidationError`. For each pair it deduplicates anchors by
  `(kind, key)` keeping the highest `share`, sorts by `(kind, str(key),
  resolution or -1)` and hashes the full anchor payload into `anchor_hash`.
  It looks up existing assets by `identity_key` (`hash_value`, `anchor_hash`).
  An entry is skipped only when both content hash and anchor hash match. For
  changed/new entries it deletes only that asset's existing `located_in` edges,
  upserts `SpatialAsset` rows with `anchor_hash`, `anchor_count` and
  `max_resolution` (max H3 resolution or `None`), upserts referenced shared
  `Polity`/`Priogrid`/`H3Cell` vertices, then creates `located_in` edges with
  `share`, `is_dominant`, `overlap_area_km2`, `match`, `approximate` and (H3)
  `resolution`. Shared spatial vertices are never deleted.
- Not part of the listed `__all__` of `graph.asset_writer` but public in type
  hints: `AnchorKind = Literal["polity", "priogrid", "h3"]`.
- Binary values in asset properties raise `IngestError` from `_properties`;
  bytes are not silently dropped.

## What to avoid

- **Do not compute or pass a polity/cell list to `SpatialAsset`.** Anchors are
  `AssetAnchor` values written by `AssetWriter`; the asset constructor only
  stores bbox/geometry metadata.
- **Do not rely on `Share` semantics without checking the denominator.**
  `share` is bounded `0..1` here; the caller defines whether it is the asset's
  share of a cell or a polity's share of the asset. Store the same convention
  across all anchors so `anchor_hash` and edge comparisons stay meaningful.
- **Do not delete shared `Point`/`Polity`/`Priogrid`/`H3Cell` vertices when an
  asset changes.** Delete only `located_in` edges originating at the asset, as
  `AssetWriter` does, so other assets and records keep their anchors.
- **Do not expect an asset with unchanged content but changed anchors to skip.**
  `anchor_hash` is compared separately; changed anchors replace the edges and
  update the asset's `anchor_hash`/`anchor_count`/`max_resolution`.
- **Do not ignore `match` and `approximate`.** They record whether an anchor
  came from bbox or exact geometry and whether it is approximate; preserve them
  when building anchors so downstream queries can filter.

## Extend or change it

- Add a new anchor kind by extending `AssetAnchor.kind`, adding validation,
  adding an upsert and link Cypher fragment in `graph/cypher.py`, extending
  `AssetWriter._link_anchors` and `_anchor_hash`/`_properties` `max_resolution`
  logic, and adding tests in [`tests/test_assets.py`](../../tests/test_assets.py).
- Add catalog properties through `data`; add fixed schema declarations in
  `graph/schema.py` `_ASSET_FIELDS`/`_ASSET_PROVENANCE` only for fields that
  need typed properties or indexes.
- Regression tests: [`tests/test_assets.py`](../../tests/test_assets.py)
  covers bbox validation, content hash identity stability, H3 resolution
  requirement, share bounds, insert vertices/edges, skip unchanged, content
  change edge replacement and anchor-only change.

Next: see the graph statements in [Cypher fragments](graph-cypher.md) and the
client in [Graph client](graph-client.md).
