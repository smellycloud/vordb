"""Tests for the temporal anchor."""

from __future__ import annotations

import unittest
from datetime import UTC, date, datetime

from vordb.errors import ValidationError
from vordb.time import BASE_YEAR, Time


class TimePrecisionTest(unittest.TestCase):
    def test_month_id_counts_from_january_1980(self) -> None:
        self.assertEqual(Time(year=1980, month=1).month_id, 1)
        self.assertEqual(Time(year=1980, month=12).month_id, 12)
        self.assertEqual(Time(year=1981, month=1).month_id, 13)

    def test_month_id_round_trips_to_year_and_month(self) -> None:
        anchor = Time(month_id=13)

        self.assertEqual(anchor.year, 1981)
        self.assertEqual(anchor.month, 1)
        self.assertEqual(anchor.precision, "month")

    def test_day_id_counts_from_1980(self) -> None:
        self.assertEqual(Time(year=1980, month=1, day=1).day_id, 1)
        self.assertEqual(Time(day_id=1).day_id, 1)

    def test_day_id_round_trips_to_a_date(self) -> None:
        anchor = Time(day_id=2)

        self.assertEqual((anchor.year, anchor.month, anchor.day), (1980, 1, 2))
        self.assertEqual(anchor.precision, "day")

    def test_week_id_counts_from_the_first_iso_week(self) -> None:
        self.assertEqual(Time(week=(BASE_YEAR, 1)).week_id, 1)
        self.assertEqual(Time(week_id=1).iso_week, 1)

    def test_datetime_uses_day_precision(self) -> None:
        anchor = Time(datetime(2020, 1, 1, tzinfo=UTC))
        expected = (date(2020, 1, 1) - date(BASE_YEAR, 1, 1)).days + 1

        self.assertEqual(anchor.precision, "day")
        self.assertEqual(anchor.day_id, expected)

    def test_year_precision_leaves_ids_unset(self) -> None:
        anchor = Time(year=2020)

        self.assertEqual(anchor.precision, "year")
        self.assertIsNone(anchor.month_id)
        self.assertIsNone(anchor.day_id)
        self.assertIsNone(anchor.week_id)

    def test_year_id_alias_matches_year(self) -> None:
        self.assertEqual(Time(year=2020).year_id, 2020)
        self.assertEqual(Time(year=2020, month=2).year_id, 2020)

    def test_derived_decade_and_century(self) -> None:
        anchor = Time(year=2020)

        self.assertEqual(anchor.decade, 2020)
        self.assertEqual(anchor.century, 21)

    def test_properties_omit_nulls(self) -> None:
        properties = Time(year=1980, month=1).to_properties()

        self.assertEqual(properties["precision"], "month")
        self.assertEqual(properties["year_id"], 1980)
        self.assertEqual(properties["month_id"], 1)
        self.assertNotIn("day_id", properties)


class TimeValidationTest(unittest.TestCase):
    def test_no_representation_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            Time()

    def test_month_out_of_range_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            Time(year=1980, month=13)

    def test_impossible_day_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            Time(year=1980, month=2, day=30)

    def test_contradictory_day_id_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            Time(day_id=5, year=1980, month=1, day=1)

    def test_nonpositive_ids_are_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            Time(month_id=0)
        with self.assertRaises(ValidationError):
            Time(week_id=0)
        with self.assertRaises(ValidationError):
            Time(day_id=0)
