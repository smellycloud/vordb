"""Canonical serialization, content hashing and identity keys.

Every comparison in VORDB runs on these functions, so they must be
deterministic: equal values serialize identically regardless of mapping order,
numeric type or enum member.

Two values with different jobs:

- :func:`payload_hash` fingerprints full record content, so an unchanged row is
  skipped and a changed row is updated.
- :func:`identity_key` names the record, so a changed row can still be found.
  It never contains the content hash.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any

from vordb.errors import ValidationError

FLOAT_PRECISION = 6
"""Decimals kept when normalizing a float for hashing."""

_SCALAR_TYPES = (bool, int, str, float, Decimal, datetime, date, Enum, bytes)

__all__ = [
    "FLOAT_PRECISION",
    "canonical",
    "canonical_json",
    "file_sha256",
    "identity_key",
    "payload_hash",
]


def file_sha256(path: Path) -> str:
    """Return the SHA-256 hex digest of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def canonical(value: Any) -> Any:
    """Return a JSON-safe value that is stable across equivalent inputs."""
    if isinstance(value, _SCALAR_TYPES) or value is None:
        return _normalize_scalar(value)
    if isinstance(value, Mapping):
        return _normalize_mapping(value)
    if isinstance(value, (set, frozenset)):
        return sorted((canonical(item) for item in value), key=repr)
    if isinstance(value, Sequence):
        return [canonical(item) for item in value]
    raise ValidationError(f"Cannot canonicalize {type(value).__name__}")


def canonical_json(payload: Any) -> str:
    """Serialize a payload with sorted keys and no incidental whitespace."""
    return json.dumps(
        canonical(payload),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )


def payload_hash(payload: Mapping[str, Any]) -> str:
    """Return the SHA-256 hex digest of a canonical payload."""
    return hashlib.sha256(canonical_json(payload).encode("ascii")).hexdigest()


def identity_key(dataset: str, fields: Mapping[str, Any]) -> str:
    """Return the readable, unique lookup key for one record."""
    if not dataset:
        raise ValidationError("dataset must not be empty")
    if not fields:
        raise ValidationError("identity fields must not be empty")
    return canonical_json({"dataset": dataset, "key": fields})


def _normalize_scalar(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, FLOAT_PRECISION)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.name
    if isinstance(value, bytes):
        return hashlib.sha256(value).hexdigest()
    return value


def _normalize_mapping(value: Mapping[Any, Any]) -> dict[str, Any]:
    items = sorted(value.items(), key=lambda item: str(item[0]))
    return {str(name): canonical(item) for name, item in items}
