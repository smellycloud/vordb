"""Spatial entities.

``Point``, ``Priogrid``, ``H3`` and ``Polity`` describe where a record sits.
Each one exposes its natural key through :meth:`identity` and the scalars a
``Data`` record denormalizes through :meth:`denormalized`.

PRIO-GRID is arithmetic only: 720 columns by 360 rows at 0.5 degrees, numbered
``gid = (row - 1) * 720 + col`` from the south-west corner, rows northward.
H3 cells are independent per resolution, capped at 6.
"""

from __future__ import annotations

import importlib
from collections.abc import Iterator
from decimal import Decimal
from typing import Any, ClassVar, Protocol, cast

import h3
from shapely.geometry import Polygon, box

from vordb.errors import ValidationError

COORDINATE_PRECISION = 6
"""Decimals kept on stored coordinates."""

H3_MAX_RESOLUTION = 6
"""Highest H3 resolution VORDB stores."""

__all__ = [
    "COORDINATE_PRECISION",
    "H3",
    "H3_MAX_RESOLUTION",
    "Point",
    "Polity",
    "Priogrid",
    "SpatialEntity",
    "SpatialLookup",
]


def _coordinate(value: float, *, low: float, high: float, name: str) -> float:
    number = float(value)
    if not low <= number <= high:
        raise ValidationError(f"{name} must be {low} to {high}, got {number}")
    return round(number, COORDINATE_PRECISION)


_INVALID_CODES = frozenset({"", "-99", "-099", "-999", "N/A", "NA", "NULL", "NONE"})
_M49_DIGITS = 3


def _clean_text(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).replace("\x00", "").strip()
    return text or None


def _stored_iso(value: object, length: int, name: str) -> str | None:
    text = _clean_text(value)
    if text is None:
        return None
    try:
        return _iso_code(text, length, name)
    except ValidationError:
        return None


def _stored_m49(value: object) -> str | None:
    text = _clean_text(value)
    if text is None:
        return None
    try:
        return _m49_code(text)
    except ValidationError:
        return None


def _iso_code(value: str | None, length: int, name: str) -> str | None:
    text = _clean_text(value)
    if text is None:
        return None
    code = text.upper()
    if code in _INVALID_CODES or len(code) != length or not code.isascii() or not code.isalpha():
        raise ValidationError(f"Invalid {name}: {value!r}")
    return code


def _m49_code(value: str | int | None) -> str | None:
    if value is None:
        return None
    text = _clean_text(str(value))
    if text is None:
        return None
    if text in _INVALID_CODES or not text.isdigit() or len(text) > _M49_DIGITS:
        raise ValidationError(f"Invalid un_m49: {value!r}")
    return text.zfill(_M49_DIGITS)


def _default_lookup() -> SpatialLookup:
    module = importlib.import_module("vordb.metadata.index")
    return cast("SpatialLookup", module.default_index())


class SpatialLookup(Protocol):
    """Metadata operations a spatial entity runs on demand."""

    def resolve_polity(
        self,
        *,
        adm0_a3: str | None = None,
        iso_a2: str | None = None,
        iso_a3: str | None = None,
        un_m49: str | int | None = None,
        name: str | None = None,
    ) -> dict[str, Any]:
        """Return one polity row for the provided identifiers."""

    def priogrids_for(self, adm0_a3: str) -> Iterator[Priogrid]:
        """Yield every priogrid cell assigned to one polity."""

    def h3_for(self, adm0_a3: str, resolution: int) -> Iterator[H3]:
        """Yield every H3 cell assigned to one polity at a resolution."""

    def priogrid_polity(self, gid: int) -> Polity | None:
        """Return the dominant polity of one priogrid cell."""

    def h3_polity(self, index: int) -> Polity | None:
        """Return the dominant polity of one H3 cell."""


class SpatialEntity:
    """Common surface for every spatial anchor."""

    label: ClassVar[str]
    key_fields: ClassVar[tuple[str, ...]]

    def identity(self) -> dict[str, Any]:
        """Return the natural key properties of this entity."""
        return {name: getattr(self, name) for name in self.key_fields}

    def extra_properties(self) -> dict[str, Any]:
        """Return properties stored beyond the natural key."""
        return {}

    def properties(self) -> dict[str, Any]:
        """Return every property stored on this entity's vertex."""
        return {**self.identity(), **self.extra_properties()}

    def denormalized(self) -> dict[str, Any]:
        """Return the scalars a ``Data`` record copies from this entity."""
        return dict(self.identity())

    def centroid(self) -> tuple[float, float] | None:
        """Return ``(lat, lon)``, or ``None`` for an area without a point."""
        return None

    def geometry(self) -> str | None:
        """Return WKT geometry, or ``None`` for a point."""
        return None

    def cell_properties(self, **fields: Any) -> dict[str, Any]:
        """Return cell fields plus centroid and WKT geometry."""
        values = dict(fields)
        lat, lon = self.centroid() or (0.0, 0.0)
        values["centroid_lat"] = lat
        values["centroid_lon"] = lon
        geometry = self.geometry()
        if geometry is not None:
            values["geometry"] = geometry
        return values

    def __eq__(self, other: object) -> bool:
        """Compare by concrete type and natural key."""
        if not isinstance(other, SpatialEntity) or type(self) is not type(other):
            return NotImplemented
        return self.identity() == other.identity()

    def __hash__(self) -> int:
        """Hash the concrete type and natural key."""
        return hash((type(self).__name__, tuple(sorted(self.identity().items()))))

    def __repr__(self) -> str:
        """Return a compact representation built from the natural key."""
        arguments = ", ".join(f"{name}={value!r}" for name, value in self.identity().items())
        return f"{type(self).__name__}({arguments})"


class Point(SpatialEntity):
    """An exact coordinate pair, or the centroid of a grid cell."""

    label = "Point"
    key_fields = ("lat", "lon")

    def __init__(self, lat: float, lon: float) -> None:
        """Validate and normalize one coordinate pair."""
        self.lat = _coordinate(lat, low=-90.0, high=90.0, name="lat")
        self.lon = _coordinate(lon, low=-180.0, high=180.0, name="lon")

    def centroid(self) -> tuple[float, float]:
        """Return the point itself."""
        return self.lat, self.lon


class Priogrid(SpatialEntity):
    """One PRIO-GRID 0.5 degree cell, computed arithmetically."""

    label = "Priogrid"
    key_fields = ("gid",)
    resolution = Decimal("0.5")
    columns = 720
    rows = 360
    cell_count = columns * rows
    origin_lat = -90.0
    origin_lon = -180.0

    def __init__(self, gid: int, *, lookup: SpatialLookup | None = None) -> None:
        """Validate a cell id in ``1..259200``."""
        number = int(gid)
        if not 1 <= number <= self.cell_count:
            raise ValidationError(f"Priogrid gid must be 1-{self.cell_count}, got {number}")
        self.gid = number
        self._lookup_ref = lookup

    @classmethod
    def at(cls, lat: float, lon: float, *, lookup: SpatialLookup | None = None) -> Priogrid:
        """Return the cell containing a coordinate pair."""
        point = Point(lat, lon)
        col = min(int((point.lon - cls.origin_lon) / float(cls.resolution)) + 1, cls.columns)
        row = min(int((point.lat - cls.origin_lat) / float(cls.resolution)) + 1, cls.rows)
        return cls((row - 1) * cls.columns + col, lookup=lookup)

    @property
    def row(self) -> int:
        """One-based row counted from the south."""
        return (self.gid - 1) // self.columns + 1

    @property
    def col(self) -> int:
        """One-based column counted from the west."""
        return (self.gid - 1) % self.columns + 1

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        """Return ``(min_lat, min_lon, max_lat, max_lon)``."""
        step = float(self.resolution)
        min_lon = self.origin_lon + (self.col - 1) * step
        min_lat = self.origin_lat + (self.row - 1) * step
        return min_lat, min_lon, min_lat + step, min_lon + step

    def centroid(self) -> tuple[float, float]:
        """Return the cell centroid as ``(lat, lon)``."""
        min_lat, min_lon, max_lat, max_lon = self.bounds
        return (min_lat + max_lat) / 2, (min_lon + max_lon) / 2

    def geometry(self) -> str:
        """Return the cell as WKT."""
        min_lat, min_lon, max_lat, max_lon = self.bounds
        return str(box(min_lon, min_lat, max_lon, max_lat).wkt)

    def extra_properties(self) -> dict[str, Any]:
        """Return the cell row, column and centroid."""
        return self.cell_properties(
            row=self.row,
            col=self.col,
            resolution=float(self.resolution),
        )

    def denormalized(self) -> dict[str, Any]:
        """Return the ``Data`` property this cell stamps."""
        return {"priogrid_gid": self.gid}

    def neighbours(self) -> list[Priogrid]:
        """Return the eight queen-contiguous cells inside the grid."""
        cells: list[Priogrid] = []
        for row_offset in (-1, 0, 1):
            for col_offset in (-1, 0, 1):
                row = self.row + row_offset
                col = self.col + col_offset
                if (
                    (row_offset or col_offset)
                    and 1 <= row <= self.rows
                    and 1 <= col <= self.columns
                ):
                    cells.append(Priogrid((row - 1) * self.columns + col, lookup=self._lookup_ref))
        return cells

    @property
    def polity(self) -> Polity | None:
        """Return the dominant polity covering this cell, or ``None``."""
        lookup = self._lookup_ref or _default_lookup()
        return lookup.priogrid_polity(self.gid)


class H3(SpatialEntity):
    """One H3 cell at a single resolution, independent of every other."""

    label = "H3Cell"
    key_fields = ("h3_index",)

    def __init__(self, index: int, *, lookup: SpatialLookup | None = None) -> None:
        """Validate an H3 cell index at resolution 0-6."""
        number = int(index)
        try:
            cell = h3.int_to_str(number)
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"Invalid H3 cell index: {number}") from exc
        if not h3.is_valid_cell(cell):
            raise ValidationError(f"Invalid H3 cell index: {number}")
        resolution = h3.get_resolution(cell)
        if resolution > H3_MAX_RESOLUTION:
            raise ValidationError(f"H3 resolution must be 0-{H3_MAX_RESOLUTION}, got {resolution}")
        self.index = number
        self.resolution = resolution
        self._lookup_ref = lookup

    @classmethod
    def at(
        cls,
        lat: float,
        lon: float,
        resolution: int,
        *,
        lookup: SpatialLookup | None = None,
    ) -> H3:
        """Return the cell containing a coordinate pair at one resolution."""
        if not 0 <= resolution <= H3_MAX_RESOLUTION:
            raise ValidationError(f"H3 resolution must be 0-{H3_MAX_RESOLUTION}, got {resolution}")
        point = Point(lat, lon)
        cell = h3.latlng_to_cell(point.lat, point.lon, resolution)
        return cls(h3.str_to_int(cell), lookup=lookup)

    @classmethod
    def from_string(cls, value: str, *, lookup: SpatialLookup | None = None) -> H3:
        """Return the cell named by a hexadecimal H3 index."""
        return cls(h3.str_to_int(value), lookup=lookup)

    @property
    def cell(self) -> str:
        """Return the hexadecimal index the h3 scalar API expects."""
        return str(h3.int_to_str(self.index))

    @property
    def data_property(self) -> str:
        """Return the denormalized ``Data`` property name."""
        return f"h3_r{self.resolution:02d}"

    @property
    def h3_index(self) -> int:
        """Return the integer cell index under its stored property name."""
        return self.index

    def extra_properties(self) -> dict[str, Any]:
        """Return the cell resolution, centroid and boundary."""
        return self.cell_properties(resolution=self.resolution)

    def denormalized(self) -> dict[str, Any]:
        """Return this cell's own resolution property."""
        return {self.data_property: self.index}

    def centroid(self) -> tuple[float, float]:
        """Return the cell centroid as ``(lat, lon)``."""
        lat, lon = h3.cell_to_latlng(self.cell)
        return float(lat), float(lon)

    def geometry(self) -> str:
        """Return the cell boundary as WKT."""
        ring = [(lon, lat) for lat, lon in h3.cell_to_boundary(self.cell)]
        return str(Polygon(ring).wkt)

    def neighbours(self) -> list[H3]:
        """Return the six cells sharing an edge with this one."""
        return [
            H3(h3.str_to_int(cell), lookup=self._lookup_ref)
            for cell in h3.grid_disk(self.cell, 1)
            if cell != self.cell
        ]

    @property
    def polity(self) -> Polity | None:
        """Return the dominant polity covering this cell, or ``None``."""
        lookup = self._lookup_ref or _default_lookup()
        return lookup.h3_polity(self.index)

    def __str__(self) -> str:
        """Return the hexadecimal index."""
        return self.cell


class Polity(SpatialEntity):
    """A political entity, keyed by its Natural Earth ``adm0_a3`` code.

    One identifier is enough to construct a polity. ``adm0_a3`` needs no I/O;
    any other identifier is resolved through a :class:`SpatialLookup`, supplied
    by the caller or defaulting to the process-wide
    :class:`~vordb.metadata.index.MetadataIndex`.
    """

    label = "Polity"
    key_fields = ("adm0_a3",)

    def __init__(  # noqa: PLR0913 - one keyword per identifier
        self,
        adm0_a3: str | None = None,
        name: str | None = None,
        *,
        iso_a2: str | None = None,
        iso_a3: str | None = None,
        un_m49: str | int | None = None,
        metadata: dict[str, Any] | None = None,
        lookup: SpatialLookup | None = None,
    ) -> None:
        """Validate the provided identifiers and optionally resolve the rest.

        Raises:
            ValidationError: No identifier is provided, a code is the ``-99``
                sentinel or malformed, or a non-``adm0_a3`` identifier is used
                without a lookup.
        """
        self._lookup_ref: SpatialLookup | None = lookup
        if adm0_a3 is None:
            provider = lookup or _default_lookup()
            row = provider.resolve_polity(
                iso_a2=iso_a2,
                iso_a3=iso_a3,
                un_m49=un_m49,
                name=name,
            )
            code = _iso_code(str(row["adm0_a3"]), 3, "adm0_a3")
            if code is None:
                raise ValidationError("Resolved polity has no adm0_a3")
            self.adm0_a3 = code
            self.name = _clean_text(name) or _clean_text(row.get("name"))
            self.iso_a2 = _stored_iso(row.get("iso_a2_eh"), 2, "iso_a2") or _stored_iso(
                row.get("iso_a2"), 2, "iso_a2"
            )
            self.iso_a3 = _stored_iso(row.get("iso_a3_eh"), 3, "iso_a3") or _stored_iso(
                row.get("iso_a3"), 3, "iso_a3"
            )
            self.un_m49 = _stored_m49(row.get("m49_code") or row.get("un_a3"))
            resolved = {
                key: value
                for key, value in row.items()
                if value is not None and key not in {"adm0_a3", "name", "iso_a2", "iso_a3", "un_a3"}
            }
            self.metadata = {**resolved, **(metadata or {})}
            self._lookup_ref = provider
            return

        code = _iso_code(adm0_a3, 3, "adm0_a3")
        if code is None:
            raise ValidationError("Polity adm0_a3 must not be empty")
        self.adm0_a3 = code
        self.name = _clean_text(name)
        self.iso_a2 = _iso_code(iso_a2, 2, "iso_a2")
        self.iso_a3 = _iso_code(iso_a3, 3, "iso_a3")
        self.un_m49 = _m49_code(un_m49)
        self.metadata = dict(metadata or {})

    def extra_properties(self) -> dict[str, Any]:
        """Return the name, identifiers and flattened metadata."""
        values = dict(self.metadata)
        if self.name is not None:
            values["name"] = self.name
        if self.iso_a2 is not None:
            values["iso_a2"] = self.iso_a2
        if self.iso_a3 is not None:
            values["iso_a3"] = self.iso_a3
        if self.un_m49 is not None:
            values["un_m49"] = self.un_m49
        return values

    def denormalized(self) -> dict[str, Any]:
        """Return the ``Data`` property this polity stamps."""
        return {"adm0_a3": self.adm0_a3}

    @property
    def priogrids(self) -> Iterator[Priogrid]:
        """Yield every priogrid cell this polity is assigned to."""
        lookup = self._lookup_ref or _default_lookup()
        return lookup.priogrids_for(self.adm0_a3)

    def h3(self, resolution: int) -> Iterator[H3]:
        """Yield every H3 cell this polity is assigned to at ``resolution``.

        Raises:
            ValidationError: The resolution is outside 0-6.
        """
        if not 0 <= resolution <= H3_MAX_RESOLUTION:
            raise ValidationError(f"H3 resolution must be 0-{H3_MAX_RESOLUTION}, got {resolution}")
        lookup = self._lookup_ref or _default_lookup()
        return lookup.h3_for(self.adm0_a3, resolution)
