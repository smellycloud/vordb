# `vordb.policies`: governance vocabulary

Five enums name licence, access, usage, sensitivity and retention values for
stored data. They are string-friendly member names stored on `Data` through
`Governance.to_properties()`; they do not enforce access control by themselves.

## Where it fits

You are here: dataset legal/access metadata → **`Governance` enums** →
`Data` governance properties on the `Data` vertex. See the
[package map](../overview.md#where-it-fits); the `Data` storage details are in
[Data](data.md#governance).

`Data` and its subclasses (`SpatialAsset`, `vordb-io` records) accept a
`Governance` object; `Governance.to_properties()` converts enum members to
their `.name`. Graph schema declares `license`, `access_level`,
`usage_permissions`, `sensitivity`, `retention_policy`, `expiration_date` and
`owner` on `Data` and `SpatialAsset`. Tests:
[`tests/test_data.py`](../../tests/test_data.py#L107),
[`tests/test_graph.py`](../../tests/test_graph.py).

## Try it

```python
from vordb import Data, Governance, Provenance
from vordb.policies import (
    AccessLevel,
    DataRetentionPolicy,
    DataSensitivity,
    LicenseType,
    UsagePermission,
)
from vordb.time import Time

governance = Governance(
    license_type=LicenseType.CC_BY,
    access_level=AccessLevel.PUBLIC,
    usage_permissions=(UsagePermission.RESEARCH, UsagePermission.EDUCATIONAL),
    sensitivity=DataSensitivity.UNCLASSIFIED,
    retention_policy=DataRetentionPolicy.INDEFINITE,
    owner="example-org",
)
record = Data(
    {"value": 1},
    time=Time(year=2024),
    provenance=Provenance(dataset="demo"),
    governance=governance,
)
print(record.to_properties()["license"])
print(record.to_properties()["access_level"])
print(record.to_properties()["usage_permissions"])
print(record.to_properties()["retention_policy"])
```

Expected output:

```text
CC_BY
PUBLIC
['RESEARCH', 'EDUCATIONAL']
INDEFINITE
```

## Contract

All enums are `enum.Enum` subclasses.

| Enum | Members |
| --- | --- |
| `LicenseType` | `CC_BY`, `CC_BY_SA`, `CC_BY_ND`, `CC_BY_NC`, `CC0`, `ODC_BY`, `ODBL`, `MIT`, `APACHE_2`, `PROPRIETARY`, `UNKNOWN`, `CUSTOM`; each has a descriptive `.value`, while stored properties use `.name` |
| `AccessLevel` | `PUBLIC`, `INTERNAL`, `RESTRICTED`, `CONFIDENTIAL`, `SENSITIVE`, `CLASSIFIED` |
| `UsagePermission` | `COMMERCIAL`, `NON_COMMERCIAL`, `RESEARCH`, `EDUCATIONAL`, `GOVERNMENT`, `PERSONAL` |
| `DataSensitivity` | `UNCLASSIFIED`, `PERSONAL`, `SENSITIVE`, `PROTECTED`, `CONFIDENTIAL`, `SECRET`, `TOP_SECRET` |
| `DataRetentionPolicy` | `NO_RETENTION`, `SHORT_TERM`, `MEDIUM_TERM`, `LONG_TERM`, `INDEFINITE`, `LEGAL_HOLD` |

`Governance` stores `license_type`, `access_level`, `usage_permissions` (tuple,
may be empty), `sensitivity`, `retention_policy`, `expiration_date` (a
`datetime.date`) and `owner`. `to_properties()` drops fields whose value is
`None` or an empty permission tuple, emits enum `.name` strings and emits
`usage_permissions` as a list of names. `expiration_date` remains a `date`
object; `canonical()` converts it to ISO text for hashing and ArcadeDB writes.

## What to avoid

- **Do not store enum `.value` text in graph properties.** Use the enum member
  in `Governance`; `to_properties()` emits `.name`. Queries compare names like
  `PUBLIC` and `CC_BY`.
- **Do not treat `Governance` as an access-control check.** Nothing in `vordb`
  blocks reads based on `access_level` or `sensitivity`; it records declared
  policy metadata. Enforce access in deployment or query policy layers.
- **Do not put governance in `Data.identity_fields` or expect it to change
  `hash_value`.** Governance is outside the content hash; update the record
  content or migrate explicitly if a governance change must be detected.
- **Do not pass raw strings to `Governance` enum fields.** The dataclass does
  not coerce them; `to_properties()` calls `.name` and fails for strings.

## Extend or change it

- Add a member to the matching enum when the vocabulary needs it; persisted
  values are member names, so renaming an existing member is a breaking change
  for stored rows and queries.
- If a new governance field must be stored, add it to `Governance`,
  `Governance.to_properties()`, `graph/schema.py` `_GOVERNANCE_PROPERTIES` and
  tests.
- Regression tests: [`tests/test_data.py`](../../tests/test_data.py) checks
  governance exclusion from the hash and property output;
  [`tests/test_graph.py`](../../tests/test_graph.py) checks stored property
  mapping.

Next: attach governance to a record in [Data](data.md).
