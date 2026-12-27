"""Temporal anchors.

``Time`` normalizes day, week, month and year precisions to offset ids from the
1980 epoch. It never creates a vertex: its values are denormalized onto a
``Data`` record by :meth:`Time.to_properties`.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Literal

from vordb.errors import ValidationError

BASE_YEAR = 1980
"""First year of the offset epoch."""

_MAX_ISO_WEEK = 53
_MONTHS_IN_YEAR = 12

Precision = Literal["year", "month", "week", "day"]

_PROPERTY_FIELDS: tuple[str, ...] = (
    "precision",
    "month",
    "month_id",
    "iso_week",
    "iso_week_year",
    "week_id",
    "day",
    "day_id",
)

__all__ = ["BASE_YEAR", "Precision", "Time"]


class Time:
    """One temporal anchor, at year, month, week or day precision."""

    __slots__ = (
        "century",
        "day",
        "day_id",
        "decade",
        "iso_week",
        "iso_week_year",
        "month",
        "month_id",
        "precision",
        "week_id",
        "year",
    )

    century: int | None
    day: int | None
    day_id: int | None
    decade: int | None
    iso_week: int | None
    iso_week_year: int | None
    month: int | None
    month_id: int | None
    precision: Precision
    week_id: int | None
    year: int | None

    def __init__(  # noqa: PLR0913 - one facade over eight accepted input forms
        self,
        dt: datetime | None = None,
        *,
        year: int | None = None,
        month: int | None = None,
        day: int | None = None,
        week: tuple[int, int] | None = None,
        month_id: int | None = None,
        week_id: int | None = None,
        day_id: int | None = None,
    ) -> None:
        """Build an anchor from any supported representation.

        Raises:
            ValidationError: No usable representation, or contradictory inputs.
        """
        self.year = self.month = self.day = None
        self.iso_week_year = self.iso_week = None
        self.month_id = self.week_id = self.day_id = None
        self.decade = self.century = None

        if dt is not None:
            self._from_date(dt.date(), "day")
            self._check_day_id(day_id)
        elif day_id is not None:
            self._from_date(
                date(BASE_YEAR, 1, 1) + timedelta(days=_positive(day_id, "day_id") - 1), "day"
            )
            self._check_date_agrees(year, month, day)
        elif day is not None and month is not None and year is not None:
            self._from_date(_valid_date(year, month, day), "day")
        elif week_id is not None:
            self._from_iso_week(*_iso_week_of(_positive(week_id, "week_id")))
        elif week is not None:
            self._from_iso_week(*week)
        elif month_id is not None:
            self._from_year_month(*_month_of(_positive(month_id, "month_id")), "month")
        elif month is not None and year is not None:
            self._from_year_month(year, _valid_month(month), "month")
        elif year is not None:
            self.precision = "year"
            self.year = year
        else:
            raise ValidationError("Time needs a datetime, an id, or a year")

        self._infer_derived()

    def _from_date(self, value: date, precision: Precision) -> None:
        self.precision = precision
        self.year = value.year
        self.month = value.month
        self.day = value.day
        iso = value.isocalendar()
        self.iso_week_year = iso[0]
        self.iso_week = iso[1]

    def _from_year_month(self, year: int, month: int, precision: Precision) -> None:
        self.precision = precision
        self.year = year
        self.month = month

    def _from_iso_week(self, iso_year: int, iso_week: int) -> None:
        if not 1 <= iso_week <= _MAX_ISO_WEEK:
            raise ValidationError(f"ISO week must be 1-{_MAX_ISO_WEEK}, got {iso_week}")
        self.precision = "week"
        self.iso_week_year = iso_year
        self.iso_week = iso_week
        self.year = iso_year
        self.month = max(1, min(_MONTHS_IN_YEAR, (iso_week - 1) // 4 + 1))

    def _infer_derived(self) -> None:
        if self.year is not None:
            self.decade = (self.year // 10) * 10
            self.century = (self.year - 1) // 100 + 1
        if self.year is not None and self.month is not None:
            self.month_id = (self.year - BASE_YEAR) * _MONTHS_IN_YEAR + self.month
        if self.iso_week_year is not None and self.iso_week is not None:
            prior = sum(_weeks_in_year(year) for year in range(BASE_YEAR, self.iso_week_year))
            self.week_id = prior + self.iso_week
        if self.year is not None and self.month is not None and self.day is not None:
            elapsed = date(self.year, self.month, self.day) - date(BASE_YEAR, 1, 1)
            self.day_id = elapsed.days + 1

    def _check_day_id(self, day_id: int | None) -> None:
        if day_id is not None and day_id != self.day_id:
            raise ValidationError(
                f"day_id={day_id} contradicts the given date (day_id={self.day_id})"
            )

    def _check_date_agrees(self, year: int | None, month: int | None, day: int | None) -> None:
        if year is None or month is None or day is None:
            return
        if (year, month, day) != (self.year, self.month, self.day):
            raise ValidationError(
                f"day_id resolves to {self.year}-{self.month}-{self.day}, not {year}-{month}-{day}"
            )

    @property
    def year_id(self) -> int | None:
        """Return the calendar year under its denormalized graph column name."""
        return self.year

    def to_properties(self) -> dict[str, int | str]:
        """Return every non-null temporal property for denormalization."""
        values: dict[str, int | str | None] = {
            name: getattr(self, name) for name in _PROPERTY_FIELDS
        }
        values["year_id"] = self.year
        return {name: value for name, value in values.items() if value is not None}

    def __repr__(self) -> str:
        """Return a compact representation."""
        return f"Time(precision={self.precision}, year={self.year}, month={self.month}, day={self.day})"


def _positive(value: int, name: str) -> int:
    if value < 1:
        raise ValidationError(f"{name} must be a positive integer, got {value}")
    return value


def _valid_month(month: int) -> int:
    if not 1 <= month <= _MONTHS_IN_YEAR:
        raise ValidationError(f"month must be 1-{_MONTHS_IN_YEAR}, got {month}")
    return month


def _valid_date(year: int, month: int, day: int) -> date:
    try:
        return date(year, _valid_month(month), day)
    except ValueError as exc:
        raise ValidationError(f"Invalid date {year}-{month}-{day}") from exc


def _month_of(month_id: int) -> tuple[int, int]:
    offset = month_id - 1
    return BASE_YEAR + offset // _MONTHS_IN_YEAR, offset % _MONTHS_IN_YEAR + 1


def _weeks_in_year(year: int) -> int:
    return date(year, 12, 28).isocalendar()[1]


def _iso_week_of(week_id: int) -> tuple[int, int]:
    remaining = week_id
    year = BASE_YEAR
    while remaining > (weeks := _weeks_in_year(year)):
        remaining -= weeks
        year += 1
    return year, remaining
