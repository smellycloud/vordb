"""Tests for data records, identity and hashing."""

from __future__ import annotations

import unittest
from collections.abc import Callable
from typing import Any

from vordb.data import Data, Governance, ImageData, Numeric, Provenance, Text
from vordb.errors import ValidationError
from vordb.policies import AccessLevel, LicenseType
from vordb.space import H3, H3_MAX_RESOLUTION, Point, Polity, Priogrid
from vordb.time import Time


class Event(Data):
    """A record with a declared source key."""

    dataset = "test_events"
    identity_fields = ("event_id",)

    def __init__(self, event_id: int, **options: Any) -> None:
        """Store the declared identity fields and forward the base options."""
        self.event_id = event_id
        super().__init__({"event_id": event_id, "deaths": (event_id or 0) * 2}, **options)


class Sample(Numeric):
    """A numeric record that declares its dataset."""

    dataset = "test_samples"


class DataValidationTest(unittest.TestCase):
    def test_zero_is_a_valid_value(self) -> None:
        record = Sample(value=0.0, space=Point(0.0, 0.0), time=Time(year=2020))

        self.assertEqual(record.value, 0.0)

    def test_invalid_records_are_rejected(self) -> None:
        cases: tuple[tuple[Callable[..., Data], dict[str, Any]], ...] = (
            (Numeric, {"value": 1.0}),
            (Numeric, {"value": None}),
            (Sample, {"value": 1.0}),
            (Event, {"event_id": None}),
            (ImageData, {"value": "not-bytes"}),
            (Text, {"value": 1}),
        )

        for factory, arguments in cases:
            with (
                self.subTest(factory=factory.__name__, arguments=arguments),
                self.assertRaises(ValidationError),
            ):
                factory(**arguments)


class IdentityTest(unittest.TestCase):
    def test_declared_fields_name_the_record(self) -> None:
        self.assertEqual(Event(7).identity(), {"event_id": 7})

    def test_space_and_time_name_the_record_when_undeclared(self) -> None:
        record = Sample(value=2.0, space=Point(1.0, 2.0), time=Time(year=2020))

        self.assertEqual(record.identity()["space"], {"lat": 1.0, "lon": 2.0})
        self.assertEqual(record.identity()["time"]["year"], 2020)

    def test_identity_key_includes_the_dataset(self) -> None:
        self.assertIn('"dataset":"test_events"', Event(7).identity_key)
        self.assertIn(
            '"dataset":"test_samples"', Sample(value=1.0, space=Point(1.0, 2.0)).identity_key
        )

    def test_provenance_dataset_overrides_the_class(self) -> None:
        record = Sample(value=1.0, space=Point(0.0, 0.0), provenance=Provenance(dataset="other"))

        self.assertEqual(record.dataset, "other")


class HashTest(unittest.TestCase):
    def test_keys_are_stable_and_distinct(self) -> None:
        for attribute in ("identity_key", "hash_value"):
            with self.subTest(attribute=attribute):
                self.assertEqual(getattr(Event(7), attribute), getattr(Event(7), attribute))
                self.assertNotEqual(getattr(Event(7), attribute), getattr(Event(8), attribute))

    def test_hash_changes_with_space_and_time(self) -> None:
        base = Sample(value=1.0, space=Point(0.0, 0.0), time=Time(year=2020))
        moved = Sample(value=1.0, space=Point(0.0, 1.0), time=Time(year=2020))
        later = Sample(value=1.0, space=Point(0.0, 0.0), time=Time(year=2021))

        self.assertNotEqual(base.hash_value, moved.hash_value)
        self.assertNotEqual(base.hash_value, later.hash_value)

    def test_hash_rounds_floats(self) -> None:
        first = Sample(value=1.0, space=Point(0.0, 0.0))
        second = Sample(value=1.0000000001, space=Point(0.0, 0.0))

        self.assertEqual(first.hash_value, second.hash_value)

    def test_provenance_is_outside_the_hash(self) -> None:
        first = Event(7, provenance=Provenance(source="aaa"))
        second = Event(7, provenance=Provenance(source="bbb", comment="revised"))

        self.assertEqual(first.hash_value, second.hash_value)

    def test_governance_is_outside_the_hash(self) -> None:
        first = Event(7)
        second = Event(7, governance=Governance(license_type=LicenseType.CC_BY))

        self.assertEqual(first.hash_value, second.hash_value)


class StampTest(unittest.TestCase):
    def test_point_stamps_every_grid(self) -> None:
        record = Sample(value=1.0, space=Point(0.0, 0.0))

        self.assertEqual(record.stamps["lat"], 0.0)
        self.assertEqual(record.stamps["priogrid_gid"], 129_961)
        self.assertEqual(len([name for name in record.stamps if name.startswith("h3_r")]), 7)

    def test_priogrid_anchor_uses_its_centroid(self) -> None:
        record = Sample(value=1.0, space=Priogrid(1))

        self.assertEqual(record.stamps["lat"], -89.75)
        self.assertEqual(record.stamps["priogrid_gid"], 1)
        self.assertEqual(record.stamps["source_grid"], "Priogrid")

    def test_h3_anchor_keeps_the_exact_cell(self) -> None:
        lat, lon = Priogrid(1).centroid()
        cell = H3.at(lat, lon, 4)

        record = Sample(value=1.0, space=cell)

        self.assertEqual(record.stamps["h3_r04"], cell.index)
        self.assertEqual(record.stamps["source_grid"], "H3Cell")

    def test_polity_anchor_stamps_only_the_code(self) -> None:
        record = Sample(value=1.0, space=Polity("swe"))

        self.assertEqual(record.stamps, {"adm0_a3": "SWE"})

    def test_no_space_means_no_stamps(self) -> None:
        self.assertEqual(Event(7).stamps, {})

    def test_h3_ladder_stops_at_the_cap(self) -> None:
        record = Sample(value=1.0, space=Point(0.0, 0.0))

        self.assertIn(f"h3_r{H3_MAX_RESOLUTION:02d}", record.stamps)
        self.assertNotIn(f"h3_r{H3_MAX_RESOLUTION + 1:02d}", record.stamps)


class PropertyTest(unittest.TestCase):
    def test_properties_carry_data_stamps_time_and_keys(self) -> None:
        record = Sample(
            value=3.5,
            space=Point(0.0, 0.0),
            time=Time(year=2020, month=5),
            provenance=Provenance(source="census"),
            governance=Governance(access_level=AccessLevel.PUBLIC),
        )

        properties = record.to_properties()
        self.assertEqual(properties["value"], 3.5)
        self.assertEqual(properties["priogrid_gid"], 129_961)
        self.assertEqual(properties["month_id"], 485)
        self.assertEqual(properties["source"], "census")
        self.assertEqual(properties["access_level"], "PUBLIC")
        self.assertEqual(properties["hash_value"], record.hash_value)
        self.assertEqual(properties["identity_key"], record.identity_key)

    def test_unset_optional_properties_are_omitted(self) -> None:
        properties = Event(7).to_properties()

        self.assertNotIn("source", properties)
        self.assertNotIn("owner", properties)
        self.assertNotIn("day_id", properties)
