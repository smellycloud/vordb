# `vordb.data`: one `Data` record and its payload types

`Data` is one source row: validate it, compute its spatial stamps and its
identity/hash, and return the property mapping stored on a `Data` vertex.
Subclasses declare a `dataset` and either `identity_fields` or derive identity
from space and time.

## Where it fits

You are here: source row → **`Data` construction** → `GraphWriter.save` or a
batch writer → ArcadeDB. The full write path is in the
[architecture write diagram](../architecture.md#write-path-for-one-record) and the
[package overview](../overview.md#where-it-fits).

Callers construct subclasses in scripts, `vordb-io` extractors and tests.
`GraphWriter` consumes `identity_key`, `hash_payload()` and `to_properties()`;
`GraphReader` returns stored property mappings. See
[Graph writes](graph-writes.md), [Graph reads](graph-reads.md) and
[Space](space.md) for the anchor classes stamped onto a record.

## Try it

```python
from vordb import Data, Governance, Provenance
from vordb.policies import LicenseType
from vordb.time import Time


class Reading(Data):
    dataset = "demo_readings"
    identity_fields = ("reading_id",)

    def __init__(self, reading_id: int, value: float, **options: object) -> None:
        self.reading_id = reading_id
        super().__init__({"reading_id": reading_id, "value": value}, **options)


original = Reading(
    7,
    12.0,
    time=Time(year=2024),
    provenance=Provenance(source="sensor-a"),
    governance=Governance(license_type=LicenseType.CC0),
)
corrected = Reading(7, 14.0, provenance=Provenance(source="sensor-b"))

print(original.identity())
print(original.identity_key == corrected.identity_key)
print(original.hash_value == corrected.hash_value)
print(original.to_properties()["license"])
print(original.provenance_properties())
```

Expected output:

```text
{'reading_id': 7}
True
False
CC0
{'source': 'sensor-a'}
```

The correction keeps its identity key and changes its hash. Provenance and
governance are stored as properties but stay outside the content hash.
`original.to_properties()` contains `license: "CC0"` because `Governance` uses
enum member names.

## Contract

```python
Data(
    data: Mapping[str, Any],
    *,
    space: SpatialEntity | None = None,
    time: Time | None = None,
    provenance: Provenance | None = None,
    governance: Governance | None = None,
)
```

- `dataset: ClassVar[str]` is required on concrete subclasses unless
  `Provenance(dataset=...)` supplies it. `provenance.dataset` overrides the
  class value.
- `identity_fields: ClassVar[tuple[str, ...]]` names attributes read with
  `getattr` during construction. Set those attributes **before**
  `super().__init__()`. An empty tuple derives identity from space and/or time.
- `Data.__init__` raises `ValidationError` when the dataset is empty, `data` is
  empty or all values are `None`, a declared identity attribute is `None`, or
  identity fields are empty. After construction `validate()` runs; subclasses
  override it for extra invariants.
- `identity_key` is canonical JSON from `hashing.identity_key(dataset,
  identity())`; `hash_value` is SHA-256 over `hash_payload()`.
- `hash_payload()` covers `dataset`, `data`, `stamps` (without `source_grid`)
  and `time.to_properties()`. It excludes `provenance`, `governance` and
  `source_grid`. Floats in the payload are rounded to 6 decimals by hashing.
- `to_properties()` merges dataset, payload, spatial stamps, time properties,
  non-null `source` and `comment`, governance fields, `identity_key` and
  `hash_value`. Unset optional properties are omitted.

### `Provenance`

`Provenance(source=None, comment=None, dataset=None)` is a frozen dataclass
holding where a record came from outside its measured content. `dataset` is
the identity namespace override; `source` and `comment` become vertex
properties via `Data.provenance_properties()`.

### `Governance`

`Governance(...)` is a frozen dataclass holding licence, access, usage,
sensitivity, retention, expiration date and owner. `Governance.to_properties()`
returns non-null keys `license`, `access_level`, `usage_permissions`,
`sensitivity`, `retention_policy`, `expiration_date`, `owner`; enum values
become member names and `usage_permissions` becomes a list. See
[Policies](policies.md).

### `Data.validate()`

Hook for subclass invariants, called at the end of construction after keys and
hashes are computed. Default does nothing. Raise `ValidationError` for invalid
combinations.

### `Data.identity()`

Returns `{name: getattr(self, name)}` for declared `identity_fields`, raising
`ValidationError` when any value is `None`. With no declared fields it returns
`{"space": space.identity()}` and/or `{"time": {precision, day_id, month_id,
year}}` with null identifiers omitted. A record with no space/time and no
declared fields has empty identity and fails in `hashing.identity_key`.

### `Data.to_properties()`

Returns the dict written to ArcadeDB. Spatial stamps depend on `space`:
Polity → `adm0_a3`; Point/Priogrid/H3 → `lat`, `lon`, `priogrid_gid`,
`h3_r00`..`h3_r06` from the point or cell centroid, plus `source_grid` for
Priogrid/H3 and the cell's own `h3_rNN` for H3. Polity has no centroid and
therefore adds no grid stamps.

### `Data.provenance_properties()`

Returns only the non-null `source` and `comment` fields.

### `Data.hash_payload()`

Returns the exact mapping hashed for `hash_value`. Changing `stamps`, time,
dataset or payload changes the hash; changing provenance/governance does not.

### `SingleValue`, `Numeric`, `Text`, `ImageData`

`SingleValue` is an abstract `Data` subclass holding exactly one `value`,
coerced by the abstract `coerce(value)` method before calling `Data.__init__`
with `{"value": self.value}`.

| Class | Coercion | Rejects |
| --- | --- | --- |
| `Numeric` | `float(value)` | `None` → `ValidationError` |
| `Text` | requires `str` | non-strings → `ValidationError` |
| `ImageData` | requires `bytes` | non-bytes → `ValidationError`; note `GraphWriter` rejects binary properties with `IngestError` until an explicit encoder exists |

All accept the same keyword options (`space`, `time`, `provenance`,
`governance`) as `Data`.

## What to avoid

- **Never put the measured value in `identity_fields`.** A correction would get
  a new key and insert a second record. Use a source identifier that survives
  edits, or derive identity from space and time.
- **Do not rely on `identity_fields` reading the payload dict.** Set the
  attribute on `self` before `super().__init__()`; `Data.identity()` reads
  attributes, not `self.data`.
- **Do not expect provenance changes to update a stored record.** Identical
  identity and payload plus changed provenance still produces the same
  `hash_value`; edit content or add a payload field if the change must be
  detected.
- **Do not pass raw `bytes` from `ImageData` to the JSON graph writer.**
  `GraphWriter` raises `IngestError`; add an explicit encoder first.

## Extend or change it

- Add a concrete record type by subclassing `Data` or `SingleValue`; test that
  a correction keeps `identity_key` and changes `hash_value` (see
  [`tests/test_data.py`](../../tests/test_data.py#L58)).
- Override `validate()` for domain invariants; raise `ValidationError`.
- If you change `hash_payload()` or `_spatial_stamps()`, update
  [`tests/test_data.py`](../../tests/test_data.py) and any hashes documented in
  ingest packages.
- Regression tests: [`tests/test_data.py`](../../tests/test_data.py) covers
  validation, identity, hash stability/exclusions, stamps and properties;
  [`tests/test_assets.py`](../../tests/test_assets.py) covers the subclass
  `SpatialAsset`.

Next: choose an anchor in [Space](space.md) or see how `GraphWriter` stores the
record in [Graph writes](graph-writes.md).
