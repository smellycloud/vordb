"""Lazy polity lookups and cross-level membership from Iceberg metadata.

The index resolves one of ``adm0_a3``, ``iso_a2``, ``iso_a3`` or ``un_m49`` to
the canonical polity, then pages the polity-to-cell tables so a large polity
never materializes every cell on the driver at once.

``polity.priogrids`` and ``polity.h3`` return every cell the polity is assigned
to, including border cells it shares with another polity. The reverse direction
returns the dominant polity of one cell.
"""

# ruff: noqa: S608 - every value is a bound literal and every identifier comes
# from vordb.metadata.tables.qualified.

from __future__ import annotations

import importlib
from collections.abc import Iterator, Mapping
from functools import lru_cache
from typing import Any, Final, cast

from vordb.config import Settings
from vordb.errors import ValidationError
from vordb.metadata.build import SparkLike
from vordb.metadata.tables import (
    POLITIES,
    POLITY_PRIOGRID,
    UN_M49,
    polity_h3,
    qualified,
)
from vordb.space import (
    H3,
    Polity,
    Priogrid,
    _iso_code,
    _m49_code,
    _stored_iso,
    _stored_m49,
)

__all__ = ["MetadataIndex", "default_index"]

_DEFAULT_PAGE_SIZE: Final = 50_000
_SOVEREIGN_TYPES: Final = frozenset({"Sovereign country", "Country"})
_POLITY_COLUMNS: Final[tuple[str, ...]] = (
    "adm0_a3",
    "name",
    "iso_a2",
    "iso_a3",
    "un_a3",
    "iso_a2_eh",
    "iso_a3_eh",
    "iso_n3",
    "iso_n3_eh",
    "wb_a2",
    "wb_a3",
    "name_long",
    "formal_en",
    "sovereignt",
    "type",
    "continent",
    "region_un",
    "subregion",
    "region_wb",
    "area_km2",
)
_POLITY_EXTRAS: Final[tuple[str, ...]] = (
    "iso_a2_eh",
    "iso_a3_eh",
    "iso_n3",
    "iso_n3_eh",
    "wb_a2",
    "wb_a3",
    "name_long",
    "formal_en",
    "sovereignt",
    "type",
    "continent",
    "region_un",
    "subregion",
    "region_wb",
    "area_km2",
)


class MetadataIndex:
    """Read polity and cell assignments from the ``metadata`` tables."""

    def __init__(
        self,
        spark: SparkLike,
        *,
        catalog: str = "vordb",
        page_size: int = _DEFAULT_PAGE_SIZE,
    ) -> None:
        """Bind one Spark session, catalog and page size.

        Raises:
            ValidationError: The catalog is empty or the page size is not positive.
        """
        if not catalog:
            raise ValidationError("catalog must not be empty")
        if page_size < 1:
            raise ValidationError(f"page_size must be positive, got {page_size}")
        self._spark = spark
        self._catalog = catalog
        self._page_size = page_size
        self._polity_cache: dict[str, Polity] = {}

    @classmethod
    def connect(cls) -> MetadataIndex:
        """Open the configured Spark session and catalog."""
        commands = importlib.import_module("vordb.metadata.commands")
        return cls(cast("SparkLike", commands.spark_session()), catalog=Settings.load().catalog)

    def polity(
        self,
        *,
        adm0_a3: str | None = None,
        iso_a2: str | None = None,
        iso_a3: str | None = None,
        un_m49: str | int | None = None,
        name: str | None = None,
    ) -> Polity:
        """Return the one polity matching every provided identifier.

        Raises:
            ValidationError: No identifier is provided, a code is invalid, no
                polity matches, or more than one polity matches.
        """
        return _polity_from_row(
            self.resolve_polity(
                adm0_a3=adm0_a3,
                iso_a2=iso_a2,
                iso_a3=iso_a3,
                un_m49=un_m49,
                name=name,
            ),
            self,
        )

    def resolve_polity(
        self,
        *,
        adm0_a3: str | None = None,
        iso_a2: str | None = None,
        iso_a3: str | None = None,
        un_m49: str | int | None = None,
        name: str | None = None,
    ) -> dict[str, Any]:
        """Return one polity row matching every provided identifier.

        Raises:
            ValidationError: No identifier is provided, a code is invalid, no
                polity matches, or more than one polity matches.
        """
        if not any(value is not None for value in (adm0_a3, iso_a2, iso_a3, un_m49, name)):
            raise ValidationError("At least one polity identifier is required")

        conditions: list[str] = []
        join = (
            f" LEFT JOIN {qualified(UN_M49, self._catalog)} m"
            " ON m.iso_a3 = CASE"
            " WHEN p.iso_a3_eh IN ('-99', '-099', '') OR p.iso_a3_eh IS NULL"
            " THEN p.iso_a3 ELSE p.iso_a3_eh END"
        )
        if adm0_a3 is not None:
            conditions.append(f"p.adm0_a3 = {_literal(_adm0_a3(adm0_a3))}")
        if iso_a2 is not None:
            code = _iso_code(iso_a2, 2, "iso_a2")
            conditions.append(
                f"(p.iso_a2_eh = {_literal(str(code))} OR p.iso_a2 = {_literal(str(code))})"
            )
        if iso_a3 is not None:
            code = _iso_code(iso_a3, 3, "iso_a3")
            conditions.append(
                f"(p.iso_a3_eh = {_literal(str(code))} OR p.iso_a3 = {_literal(str(code))})"
            )
        if un_m49 is not None:
            code = _m49_code(un_m49)
            conditions.append(f"m.m49_code = {_literal(str(code))}")
        if name is not None:
            conditions.append(f"lower(p.name) = lower({_literal(name)})")

        columns = ", ".join(f"p.{column}" for column in _POLITY_COLUMNS)
        columns += (
            ", CASE WHEN p.un_a3 IN ('-99', '-099', '') OR p.un_a3 IS NULL"
            " THEN m.m49_code ELSE p.un_a3 END AS m49_code"
        )
        rows = self._dicts(
            f"SELECT {columns} FROM {qualified(POLITIES, self._catalog)} p{join} "
            f"WHERE {' AND '.join(conditions)}"
        )
        if not rows:
            raise ValidationError(
                f"No polity matches {_identifiers(adm0_a3, iso_a2, iso_a3, un_m49, name)}"
            )
        if len(rows) > 1:
            preferred = [row for row in rows if row.get("type") in _SOVEREIGN_TYPES]
            if len(preferred) == 1:
                return preferred[0]
            matches = sorted(f"{row['adm0_a3']} ({row.get('type')})" for row in rows)
            raise ValidationError(f"Ambiguous polity; matches {matches}")
        return rows[0]

    def priogrids_for(self, adm0_a3: str) -> Iterator[Priogrid]:
        """Yield every priogrid cell assigned to one polity.

        Raises:
            ValidationError: The polity code is invalid.
        """
        code = _adm0_a3(adm0_a3)
        table = qualified(POLITY_PRIOGRID, self._catalog)
        last = 0
        while True:
            values = self._scalars(
                f"SELECT gid FROM {table} WHERE adm0_a3 = {_literal(code)} AND gid > {last} "
                f"ORDER BY gid LIMIT {self._page_size}"
            )
            if not values:
                return
            for value in values:
                last = int(value)
                yield Priogrid(last, lookup=self)
            if len(values) < self._page_size:
                return

    def h3_for(self, adm0_a3: str, resolution: int) -> Iterator[H3]:
        """Yield every H3 cell assigned to one polity at a resolution.

        Raises:
            ValidationError: The polity code or resolution is invalid.
        """
        code = _adm0_a3(adm0_a3)
        table = qualified(polity_h3(resolution), self._catalog)
        last = 0
        while True:
            values = self._scalars(
                f"SELECT h3_index FROM {table} WHERE adm0_a3 = {_literal(code)} "
                f"AND h3_index > {last} ORDER BY h3_index LIMIT {self._page_size}"
            )
            if not values:
                return
            for value in values:
                last = int(value)
                yield H3(last, lookup=self)
            if len(values) < self._page_size:
                return

    def priogrid_polity(self, gid: int) -> Polity | None:
        """Return the dominant polity of one priogrid cell, or ``None``."""
        cell = Priogrid(gid)
        rows = self._scalars(
            f"SELECT adm0_a3 FROM {qualified(POLITY_PRIOGRID, self._catalog)} "
            f"WHERE gid = {cell.gid} AND is_dominant AND adm0_a3 IS NOT NULL "
            "ORDER BY share DESC LIMIT 1"
        )
        return self._polity_by_code(str(rows[0])) if rows else None

    def h3_polity(self, index: int) -> Polity | None:
        """Return the dominant polity of one H3 cell, or ``None``."""
        cell = H3(index)
        rows = self._scalars(
            f"SELECT adm0_a3 FROM {qualified(polity_h3(cell.resolution), self._catalog)} "
            f"WHERE h3_index = {cell.index} AND is_dominant AND adm0_a3 IS NOT NULL "
            "ORDER BY share DESC LIMIT 1"
        )
        return self._polity_by_code(str(rows[0])) if rows else None

    def _polity_by_code(self, adm0_a3: str) -> Polity:
        cached = self._polity_cache.get(adm0_a3)
        if cached is None:
            cached = self.polity(adm0_a3=adm0_a3)
            self._polity_cache[adm0_a3] = cached
        return cached

    def _dicts(self, statement: str) -> list[dict[str, Any]]:
        return [_as_dict(row) for row in self._spark.sql(statement).collect()]

    def _scalars(self, statement: str) -> list[Any]:
        return [row[0] for row in self._spark.sql(statement).collect()]


def default_index() -> MetadataIndex:
    """Return the process-wide index, opening it on first use."""
    return _open_default_index()


@lru_cache(maxsize=1)
def _open_default_index() -> MetadataIndex:
    return MetadataIndex.connect()


def _polity_from_row(row: Mapping[str, Any], index: MetadataIndex) -> Polity:
    extras = {column: row[column] for column in _POLITY_EXTRAS if row.get(column) is not None}
    return Polity(
        adm0_a3=str(row["adm0_a3"]),
        name=str(row["name"]) if row.get("name") is not None else None,
        iso_a2=_stored_iso(row.get("iso_a2_eh"), 2, "iso_a2")
        or _stored_iso(row.get("iso_a2"), 2, "iso_a2"),
        iso_a3=_stored_iso(row.get("iso_a3_eh"), 3, "iso_a3")
        or _stored_iso(row.get("iso_a3"), 3, "iso_a3"),
        un_m49=_stored_m49(row.get("m49_code") or row.get("un_a3")),
        metadata=extras,
        lookup=index,
    )


def _as_dict(row: Any) -> dict[str, Any]:
    if isinstance(row, Mapping):
        return dict(row)
    as_dict = getattr(row, "asDict", None)
    if callable(as_dict):
        return dict(as_dict(recursive=True))
    raise ValidationError("Spark returned a row without named columns")


def _adm0_a3(value: str) -> str:
    code = _iso_code(value, 3, "adm0_a3")
    if code is None:
        raise ValidationError("adm0_a3 must not be empty")
    return code


def _literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _identifiers(
    adm0_a3: str | None,
    iso_a2: str | None,
    iso_a3: str | None,
    un_m49: str | int | None,
    name: str | None,
) -> str:
    values = {
        "adm0_a3": adm0_a3,
        "iso_a2": iso_a2,
        "iso_a3": iso_a3,
        "un_m49": un_m49,
        "name": name,
    }
    return ", ".join(f"{key}={value!r}" for key, value in values.items() if value is not None)
