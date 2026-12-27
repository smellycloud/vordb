# `vordb.space`: `Point`, `Priogrid`, `H3`, `Polity` and `SpatialLookup`

`Space` classes describe where a record sits, give each entity a stable natural
key and return the scalar properties a `Data` record stamps. They are pure
value objects except for optional polity lookups, which call a
`SpatialLookup` on demand.

## Where it fits

You are here: source coordinate or government code → **space anchor** →
`Data` stamps and `GraphWriter` `where`/`located_in` edges. See the
[package map](../overview.md#where-it-fits) and [architecture spatial model](../architecture.md#spatial-model).

`Data` accepts any `SpatialEntity` as `space`; `GraphWriter`, `GraphIngester`
and `AssetWriter` write the matching `Point`, `Priogrid`, `H3Cell` and `Polity`
vertices. `MetadataIndex` implements `SpatialLookup` from Iceberg tables.
[`tests/test_space.py`](../../tests/test_space.py) protects the arithmetic and
identifier rules.

## Try it

```python
from vordb import H3, Point, Polity, Priogrid

point = Point(59.9, 10.7)
grid = Priogrid.at(59.9, 10.7)
cell = H3.at(59.9, 10.7, 6)
polity = Polity("NOR")

print(point.identity())
print(grid.gid, grid.centroid(), grid.bounds)
print(cell.resolution, cell.h3_index == cell.index, len(cell.neighbours()))
print(polity.identity(), polity.denormalized())
print(Priogrid.at(90.0, 180.0).gid)
```

Expected output (H3 index depends on the `h3` 4.5.1 library):

```text
{'lat': 59.9, 'lon': 10.7}
215662 (59.75, 10.75) (59.5, 10.5, 60.0, 11.0)
6 True 6
{'adm0_a3': 'NOR'} {'adm0_a3': 'NOR'}
259200
```

`Point` and `Priogrid` need no services. `Polity("NOR")` builds directly from
`adm0_a3`; using `Polity(iso_a3="NOR")` or `polity.priogrids` triggers the
default `MetadataIndex` and needs the configured Spark Connect session and
Iceberg metadata. `Cell.polity` needs the same lookup.

## Contract

### `SpatialEntity`

Base class for every anchor. Subclasses declare `label: ClassVar[str]` and
`key_fields: ClassVar[tuple[str, ...]]`.

| Method | Returns | Notes |
| --- | --- | --- |
| `identity()` | `{key_field: value}` | Natural key used for equality, hashing and vertex merge |
| `extra_properties()` | dict | Properties beyond the key; default `{}` |
| `properties()` | dict | `identity()` merged with `extra_properties()` |
| `denormalized()` | dict | Scalars copied onto `Data`; default `dict(identity())` |
| `centroid()` | `(lat, lon)` or `None` | `None` for an area without a point |
| `geometry()` | WKT `str` or `None` | `None` for a point |
| `cell_properties(**fields)` | dict | Adds `centroid_lat`, `centroid_lon` and optional `geometry`; missing centroid falls back to `(0.0, 0.0)` |

`__eq__` compares concrete type and `identity()`; `__hash__` hashes type name
and sorted identity; `__repr__` lists natural-key fields.

### `Point(lat, lon)`

Exact WGS84 coordinate pair rounded to 6 decimals (`COORDINATE_PRECISION`).
Accepts latitude `-90..90`, longitude `-180..180`; out-of-range input raises
`ValidationError`, while a non-numeric value raises `ValueError` from the
`float()` conversion. `Point.centroid()` returns the point itself. Stored as
`Point {lat, lon}`; `Data` stamps `lat`, `lon`, `priogrid_gid`,
`h3_r00`..`h3_r06`.

### `Priogrid(gid, *, lookup=None)`

One 0.5° PRIO-GRID cell, `gid` in `1..259200` (`columns=720`, `rows=360`,
`cell_count=259200`, `origin_lat=-90`, `origin_lon=-180`). Out-of-range values
raise `ValidationError`; non-numeric values raise `ValueError` from `int()`.

| Member | Result |
| --- | --- |
| `Priogrid.at(lat, lon, *, lookup=None)` | Cell containing the validated point; clamps edge coordinates to last row/column |
| `row` / `col` | One-based row from south / column from west |
| `bounds` | `(min_lat, min_lon, max_lat, max_lon)` |
| `centroid()` | Cell centre `(lat, lon)` |
| `geometry()` | WKT box |
| `extra_properties()` | `row`, `col`, `resolution=0.5`, centroid and WKT via `cell_properties` |
| `denormalized()` | `{"priogrid_gid": gid}` |
| `neighbours()` | Up to 8 queen-contiguous cells inside the grid |
| `polity` property | Dominant `Polity` or `None`; uses injected lookup or default `MetadataIndex` |

### `H3(index, *, lookup=None)`

One H3 cell at resolutions 0-6 (`H3_MAX_RESOLUTION = 6`). Accepts integer index;
validates via `h3.int_to_str`, `h3.is_valid_cell` and resolution. Stores
`index` and `resolution`. `H3.at(lat, lon, resolution, *, lookup=None)` locates
a cell and rejects resolutions outside 0-6; `H3.from_string(value, *,
lookup=None)` accepts hexadecimal index text.

| Member | Result |
| --- | --- |
| `cell` | Hexadecimal index string (`str(cell)` returns it) |
| `data_property` | `h3_rNN` for the cell resolution |
| `h3_index` | Stored vertex property alias for `index` |
| `extra_properties()` | `resolution`, centroid and boundary WKT |
| `denormalized()` | `{data_property: index}` |
| `centroid()` | `(lat, lon)` from `h3.cell_to_latlng` |
| `geometry()` | WKT polygon from cell boundary; longitudes first |
| `neighbours()` | The 6 edge-adjacent cells |
| `polity` property | Dominant `Polity` or `None` via lookup |

H3 resolutions are independent; there is no parent/child chain.

### `Polity(adm0_a3=None, name=None, *, iso_a2=None, iso_a3=None, un_m49=None, metadata=None, lookup=None)`

A political entity keyed by Natural Earth `adm0_a3`.

- With `adm0_a3`: validates uppercase 3-letter code with no I/O; optional
  identifiers are validated (`iso_a2` 2 letters, `iso_a3` 3 letters, `un_m49`
  digits zero-padded to 3) and `metadata` is flattened into properties.
  Sentinels `-99`, `-099`, `-999`, `N/A`, `NA`, `NULL`, `NONE`, empty values and
  malformed codes raise `ValidationError`.
- Without `adm0_a3`: requires another identifier and resolves it through
  `lookup` or default `MetadataIndex.resolve_polity`; resolved `adm0_a3`, name,
  ISO codes and M49 are normalized, extra row fields go into `metadata`, and
  the lookup is retained on the object. No match or ambiguity raises
  `ValidationError`.
- `extra_properties()` flattens `metadata` plus non-null `name`, `iso_a2`,
  `iso_a3`, `un_m49`; `denormalized()` is `{"adm0_a3": adm0_a3}`.
- `priogrids` yields every `Priogrid` assigned to the polity; `h3(resolution)`
  yields every assigned `H3` cell at a resolution and rejects out-of-range
  resolution before touching the lookup. Both page results through
  `SpatialLookup`, so large polities do not materialize all cells on the
  driver.

### `SpatialLookup`

Protocol for on-demand metadata operations:

```python
resolve_polity(*, adm0_a3=None, iso_a2=None, iso_a3=None, un_m49=None, name=None) -> dict[str, Any]
priogrids_for(adm0_a3: str) -> Iterator[Priogrid]
h3_for(adm0_a3: str, resolution: int) -> Iterator[H3]
priogrid_polity(gid: int) -> Polity | None
h3_polity(index: int) -> Polity | None
```

Pass a custom `lookup` to any constructor to inject a test or alternate index;
the default resolves `vordb.metadata.index.default_index()` lazily on first use.
`MetadataIndex` is the production implementation; see
[Metadata index](metadata-index.md).

Constants: `COORDINATE_PRECISION = 6`, `H3_MAX_RESOLUTION = 6`.

## What to avoid

- **Do not pass strings for H3 to the constructor.** `H3` takes an integer
  index; use `H3.from_string("...")` or `H3.at(lat, lon, resolution)`.
- **Do not assume `H3` resolution 6 covers coarser levels.** Resolutions are
  independent cells; `Data` stamps all seven separately.
- **Do not build a `Polity` from `-99` or from an unvalidated code.** Sentinel
  and malformed values raise `ValidationError`; resolve through
  `MetadataIndex` when starting from `iso_a3`, `name` or `un_m49`.
- **Do not iterate `polity.h3(6)` for a huge country on the driver expecting a
  list.** It is a lazy iterator backed by paged Spark queries; consume it in
  batches or query metadata tables directly.
- **Do not call `.priogrids` or `.h3()` without configuring Spark.**
  `adm0_a3` construction and arithmetic `Priogrid.at` are offline; relations
  and `cell.polity` need the Iceberg metadata index.

## Extend or change it

- Add a new entity by subclassing `SpatialEntity`, implementing `identity`,
  `denormalized` and any centroid/geometry overrides, then teach
  `Data._spatial_stamps` how to stamp it and add graph writing in
  `GraphWriter` / `GraphIngester`.
- Add a lookup implementation by satisfying `SpatialLookup`; pass it to
  constructors or set `vordb.space._default_lookup` through
  `metadata.index.default_index`.
- Tests to extend: [`tests/test_space.py`](../../tests/test_space.py) (all four
  entities, code validation, injected lookup, paging expectations) and
  [`tests/test_metadata_index.py`](../../tests/test_metadata_index.py) (Spark
  lookup behaviour).

Next: combine a space with a [Time](time.md) anchor or construct a
[Data](data.md) record.
