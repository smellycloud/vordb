"""The ``Data`` record and its typed subclasses.

One ``Data`` vertex is one source row: its columns become properties. Space and
time are optional; at least one data value is required.

Two derived strings travel with every record:

- ``identity_key`` locates the existing vertex for an update, built from the
  dataset and the subclass's declared identity fields (or from space and time
  when it declares none).
- ``hash_value`` fingerprints the content, so an identical row is skipped and a
  changed one is written in place.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any, ClassVar, TypeVar

from vordb.errors import ValidationError
from vordb.hashing import identity_key, payload_hash
from vordb.policies import (
    AccessLevel,
    DataRetentionPolicy,
    DataSensitivity,
    LicenseType,
    UsagePermission,
)
from vordb.space import H3, H3_MAX_RESOLUTION, Polity, Priogrid, SpatialEntity
from vordb.time import Time

__all__ = ["Data", "Governance", "ImageData", "Numeric", "Provenance", "SingleValue", "Text"]

T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class Provenance:
    """Where the record came from, outside its measured content.

    ``dataset`` is the identity namespace. It may be declared once on the
    subclass or passed here for an ad-hoc record.
    """

    source: str | None = None
    comment: str | None = None
    dataset: str | None = None


@dataclass(frozen=True, slots=True)
class Governance:
    """Licence, access and retention attached to a record."""

    license_type: LicenseType | None = None
    access_level: AccessLevel | None = None
    usage_permissions: tuple[UsagePermission, ...] = ()
    sensitivity: DataSensitivity | None = None
    retention_policy: DataRetentionPolicy | None = None
    expiration_date: date | None = None
    owner: str | None = None

    def to_properties(self) -> dict[str, Any]:
        """Return every non-null governance property."""
        values: dict[str, Any] = {
            "license": self.license_type.name if self.license_type else None,
            "access_level": self.access_level.name if self.access_level else None,
            "usage_permissions": [item.name for item in self.usage_permissions] or None,
            "sensitivity": self.sensitivity.name if self.sensitivity else None,
            "retention_policy": self.retention_policy.name if self.retention_policy else None,
            "expiration_date": self.expiration_date,
            "owner": self.owner,
        }
        return {name: value for name, value in values.items() if value is not None}


class Data:
    """One observation. Subclasses declare ``dataset`` and their own columns."""

    dataset: str = ""
    """Stable namespace for the identity key. Declare it on every concrete class."""

    identity_fields: ClassVar[tuple[str, ...]] = ()
    """Attributes that locate the record. Empty means "derive from space and time"."""

    def __init__(
        self,
        data: Mapping[str, Any],
        *,
        space: SpatialEntity | None = None,
        time: Time | None = None,
        provenance: Provenance | None = None,
        governance: Governance | None = None,
    ) -> None:
        """Validate the record, then derive its spatial stamps, key and hash.

        Subclasses set their own attributes before calling this constructor,
        because :meth:`identity_fields` is read from them.

        Raises:
            ValidationError: Invalid dataset, missing data, or unusable identity.
        """
        self.space = space
        self.time = time
        self.provenance = provenance or Provenance()
        self.governance = governance or Governance()
        self.data: dict[str, Any] = dict(data)
        self.dataset = self.provenance.dataset or type(self).dataset
        if not self.dataset:
            raise ValidationError("Data needs a dataset, on the class or in provenance")

        self._require_data()
        self.stamps = self._spatial_stamps()
        self.identity_key = identity_key(self.dataset, self.identity())
        self.hash_value = payload_hash(self.hash_payload())
        self.validate()

    def validate(self) -> None:
        """Check subclass invariants. Override as needed."""

    def identity(self) -> dict[str, Any]:
        """Return the fields that locate this record.

        Uses ``identity_fields`` when declared, otherwise space and time.
        """
        if self.identity_fields:
            values = {name: getattr(self, name) for name in self.identity_fields}
            missing = sorted(name for name, value in values.items() if value is None)
            if missing:
                raise ValidationError(f"Missing identity fields: {missing}")
            return values
        derived: dict[str, Any] = {}
        if self.space is not None:
            derived["space"] = self.space.identity()
        if self.time is not None:
            identifiers: dict[str, Any] = {
                "precision": self.time.precision,
                "day_id": self.time.day_id,
                "month_id": self.time.month_id,
                "year": self.time.year,
            }
            derived["time"] = {
                name: value for name, value in identifiers.items() if value is not None
            }
        return derived

    def to_properties(self) -> dict[str, Any]:
        """Return the complete property set stored on the vertex."""
        values: dict[str, Any] = {"dataset": self.dataset}
        values.update(self.data)
        values.update(self.stamps)
        if self.time is not None:
            values.update(self.time.to_properties())
        values.update(self.provenance_properties())
        values.update(self.governance.to_properties())
        values["identity_key"] = self.identity_key
        values["hash_value"] = self.hash_value
        return values

    def provenance_properties(self) -> dict[str, Any]:
        """Return the non-null provenance properties."""
        return {
            name: value
            for name, value in (
                ("source", self.provenance.source),
                ("comment", self.provenance.comment),
            )
            if value is not None
        }

    def hash_payload(self) -> dict[str, Any]:
        """Return the exact content ``hash_value`` covers.

        Content, temporal properties and spatial stamps. Provenance and
        governance stay out: they describe the record, they are not the
        observation. ``source_grid`` stays out because it is provenance too.
        """
        stamps = {name: value for name, value in self.stamps.items() if name != "source_grid"}
        return {
            "dataset": self.dataset,
            "data": self.data,
            "stamps": stamps,
            "time": self.time.to_properties() if self.time is not None else {},
        }

    def _require_data(self) -> None:
        if not self.data:
            raise ValidationError("Data needs at least one data field")
        if all(value is None for value in self.data.values()):
            raise ValidationError("Data needs at least one non-null data value")

    def _spatial_stamps(self) -> dict[str, Any]:
        space = self.space
        if space is None:
            return {}
        if isinstance(space, Polity):
            return space.denormalized()
        centroid = space.centroid()
        if centroid is None:
            return {}
        lat, lon = centroid
        stamps: dict[str, Any] = {"lat": lat, "lon": lon}
        stamps.update(_grid_stamps(lat, lon))
        if isinstance(space, (Priogrid, H3)):
            stamps["source_grid"] = space.label
        if isinstance(space, H3):
            stamps[space.data_property] = space.index
        return stamps


def _grid_stamps(lat: float, lon: float) -> dict[str, Any]:
    stamps: dict[str, Any] = {"priogrid_gid": Priogrid.at(lat, lon).gid}
    for resolution in range(H3_MAX_RESOLUTION + 1):
        stamps[f"h3_r{resolution:02d}"] = H3.at(lat, lon, resolution).index
    return stamps


class SingleValue(Data, ABC):
    """A record holding exactly one value, possibly at a place and time."""

    value: Any

    def __init__(self, *, value: Any, **options: Any) -> None:
        """Store the coerced value, then run the shared construction."""
        self.value = self.coerce(value)
        super().__init__({"value": self.value}, **options)

    @abstractmethod
    def coerce(self, value: Any) -> Any:
        """Validate and normalize the raw value."""


class Numeric(SingleValue):
    """A single measured number."""

    def coerce(self, value: Any) -> float:
        """Return the value as a float."""
        if value is None:
            raise ValidationError("Numeric.value must not be None")
        return float(value)


class Text(SingleValue):
    """A single text value."""

    def coerce(self, value: Any) -> str:
        """Return the value as a string."""
        return _as(value, str, "Text.value must be a string")


class ImageData(SingleValue):
    """A single encoded image."""

    def coerce(self, value: Any) -> bytes:
        """Return the value as bytes."""
        return _as(value, bytes, "ImageData.value must be bytes")


def _as(value: Any, kind: type[T], message: str) -> T:
    if not isinstance(value, kind):
        raise ValidationError(message)
    return value
