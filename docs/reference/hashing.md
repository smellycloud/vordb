# `vordb.hashing`: canonical values, identity keys and content hashes

`vordb.hashing` makes every equality comparison deterministic. The same value
produces the same JSON and SHA-256 regardless of mapping order, set order,
numeric type, date/datetime representation, enum member or binary input.

## Where it fits

You are here: record value or file → **canonical bytes and SHA-256** →
`Data.identity_key` / `Data.hash_value` → `GraphWriter` skip/update decisions.
See the [write path](../architecture.md#write-path-for-one-record).

Callers: `Data.__init__` builds `identity_key` and `hash_value`;
`GraphWriter` and `batch writers` compare hashes; `AssetWriter` hashes anchors
with `payload_hash`; `naturalearth.checksum` and `metadata.unm49.checksum`
alias `file_sha256`; `vordb-io` hashes downloaded files and record properties.
Tests: [`tests/test_data.py`](../../tests/test_data.py#L80) and
[`tests/test_metadata.py`](../../tests/test_metadata.py).

## Try it

```python
from vordb.hashing import canonical, canonical_json, identity_key, payload_hash

print(canonical({"b": 1.23456789, "a": {"z", "y"}}))
print(canonical_json({"b": 1, "a": 2}))
print(identity_key("demo", {"id": 7}))
print(payload_hash({"a": 1}) == payload_hash({"a": 1.0}))
print(canonical({"x": 1.2345674}))
```

Expected output:

```text
{'a': ['y', 'z'], 'b': 1.234568}
{"a":2,"b":1}
{"dataset":"demo","key":{"id":7}}
False
{'x': 1.234567}
```

`canonical()` rounds to 6 decimals, so `1.2345674` becomes `1.234567`; inside
`payload_hash`, `1` and `1.0` still serialize as different JSON tokens, so the
hashes differ. Normalize numeric input types before hashing when equivalence
matters.

## Contract

```python
FLOAT_PRECISION = 6

file_sha256(path: Path) -> str
canonical(value: Any) -> Any
canonical_json(payload: Any) -> str
payload_hash(payload: Mapping[str, Any]) -> str
identity_key(dataset: str, fields: Mapping[str, Any]) -> str
```

- `file_sha256(path)` streams a file in 1 MiB blocks and returns a lowercase
  SHA-256 hex digest. Raises `OSError` if the file cannot be opened.
- `canonical(value)` accepts `None`, `bool`, `int`, `str`, `float`, `Decimal`,
  `datetime`, `date`, `Enum`, `bytes`, mappings, sequences and sets/frozensets.
  Lowercases nothing; sorts mapping items by `str(key)` and stringifies keys;
  sorts sets by `repr` of their canonical form; converts `Decimal` to string,
  dates/datetimes to ISO 8601, enums to their `.name`, bytes to their SHA-256
  digest and floats rounded to `FLOAT_PRECISION` (banker's rounding via
  `round`). Other objects raise `ValidationError`.
- `canonical_json(payload)` emits sorted-key JSON with separators `(",", ":")`
  and ASCII escaping (`ensure_ascii=True`).
- `payload_hash(payload)` hashes `canonical_json(payload).encode("ascii")` with
  SHA-256 and returns a 64-character hex digest.
- `identity_key(dataset, fields)` returns readable canonical JSON:
  `{"dataset": dataset, "key": fields}`. An empty dataset or empty `fields`
  mapping raises `ValidationError`. The key never contains the content hash.

Canonicalization occurs recursively. A mapping with a non-string key is
stringified only at the final canonical level; sort order uses the original
key's `str()`.

## What to avoid

- **Do not put the content hash in the identity key.** Identity locates an
  existing vertex when content changes; `Data.identity_key` deliberately uses
  only dataset and identity fields.
- **Do not pass arbitrary objects to `canonical()`.** Convert domain values to
  a supported scalar, mapping or sequence first; unsupported objects raise
  `ValidationError`.
- **Do not store `Decimal` and float interchangeably in hashed payloads.** They
  canonicalize differently (`Decimal("1.0")` becomes `"1.0"` while `1.0` stays
  a number); normalize input types before hashing.
- **Do not hash a mutable object then mutate it.** Recompute `Data` when its
  content changes; hashes are snapshots taken at construction.

## Extend or change it

- Add a supported scalar type in `_SCALAR_TYPES` and `_normalize_scalar`, then
  add a round-trip stability test in [`tests/test_data.py`](../../tests/test_data.py)
  before using it in a record type.
- Changing `FLOAT_PRECISION`, mapping normalization or JSON separators changes
  every existing `hash_value` and `identity_key`; treat it as a data migration
  that requires re-ingest or a versioned key, not a casual edit.
- Regression tests: [`tests/test_data.py`](../../tests/test_data.py) checks
  stable/distinct keys, float rounding, space/time hash changes and provenance/
  governance exclusion.

Next: see the consumers in [Data](data.md) and [Graph writes](graph-writes.md).
