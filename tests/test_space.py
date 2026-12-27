"""Tests for the spatial entities."""

from __future__ import annotations

import unittest
from collections.abc import Iterator
from typing import Any

from vordb.errors import ValidationError
from vordb.space import COORDINATE_PRECISION, H3, H3_MAX_RESOLUTION, Point, Polity, Priogrid


class PointTest(unittest.TestCase):
    def test_identity_is_the_coordinate_pair(self) -> None:
        self.assertEqual(Point(-89.75, -179.75).identity(), {"lat": -89.75, "lon": -179.75})

    def test_coordinates_are_rounded(self) -> None:
        point = Point(1.123456789, 2.987654321)

        self.assertEqual(point.lat, round(1.123456789, COORDINATE_PRECISION))
        self.assertEqual(point.lon, round(2.987654321, COORDINATE_PRECISION))

    def test_centroid_is_the_point(self) -> None:
        self.assertEqual(Point(10.0, 20.0).centroid(), (10.0, 20.0))

    def test_out_of_range_coordinates_are_rejected(self) -> None:
        for lat, lon in ((91.0, 0.0), (-91.0, 0.0), (0.0, 181.0), (0.0, -181.0)):
            with self.subTest(lat=lat, lon=lon), self.assertRaises(ValidationError):
                Point(lat, lon)

    def test_equality_uses_the_natural_key(self) -> None:
        self.assertEqual(Point(1.0, 2.0), Point(1.0, 2.0))
        self.assertNotEqual(Point(1.0, 2.0), Point(1.0, 2.000001))


class PriogridTest(unittest.TestCase):
    def test_cell_count_matches_the_half_degree_grid(self) -> None:
        self.assertEqual(Priogrid.cell_count, 259_200)

    def test_first_cell_is_the_south_west_corner(self) -> None:
        cell = Priogrid(1)

        self.assertEqual((cell.row, cell.col), (1, 1))
        self.assertEqual(cell.bounds, (-90.0, -180.0, -89.5, -179.5))
        self.assertEqual(cell.centroid(), (-89.75, -179.75))

    def test_last_cell_is_the_north_east_corner(self) -> None:
        cell = Priogrid(Priogrid.cell_count)

        self.assertEqual((cell.row, cell.col), (360, 720))
        self.assertEqual(cell.centroid(), (89.75, 179.75))

    def test_origin_falls_in_its_expected_cell(self) -> None:
        self.assertEqual(Priogrid.at(0.0, 0.0).gid, 129_961)

    def test_lookup_and_centroid_round_trip(self) -> None:
        for gid in (1, 129_961, Priogrid.cell_count):
            with self.subTest(gid=gid):
                lat, lon = Priogrid(gid).centroid()
                self.assertEqual(Priogrid.at(lat, lon).gid, gid)

    def test_identity_and_denormalized_use_different_names(self) -> None:
        cell = Priogrid(42)

        self.assertEqual(cell.identity(), {"gid": 42})
        self.assertEqual(cell.denormalized(), {"priogrid_gid": 42})

    def test_corner_cell_has_three_neighbours(self) -> None:
        self.assertEqual({cell.gid for cell in Priogrid(1).neighbours()}, {2, 721, 722})

    def test_interior_cell_has_eight_neighbours(self) -> None:
        self.assertEqual(len(Priogrid(129_961).neighbours()), 8)

    def test_out_of_range_gid_is_rejected(self) -> None:
        for gid in (0, -1, Priogrid.cell_count + 1):
            with self.subTest(gid=gid), self.assertRaises(ValidationError):
                Priogrid(gid)


class H3Test(unittest.TestCase):
    def test_resolution_is_preserved(self) -> None:
        for resolution in range(H3_MAX_RESOLUTION + 1):
            with self.subTest(resolution=resolution):
                self.assertEqual(H3.at(10.0, 20.0, resolution).resolution, resolution)

    def test_resolution_above_the_cap_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            H3.at(10.0, 20.0, H3_MAX_RESOLUTION + 1)

    def test_string_round_trip(self) -> None:
        cell = H3.at(-33.9, 18.4, 4)

        self.assertEqual(H3.from_string(str(cell)), cell)

    def test_identity_is_the_integer_index(self) -> None:
        cell = H3.at(0.0, 0.0, 2)

        self.assertEqual(cell.identity(), {"h3_index": cell.index})
        self.assertEqual(cell.denormalized(), {"h3_r02": cell.index})

    def test_neighbours_are_six_cells(self) -> None:
        cell = H3.at(10.0, 20.0, 3)

        neighbours = cell.neighbours()
        self.assertEqual(len(neighbours), 6)
        self.assertNotIn(cell, neighbours)

    def test_invalid_index_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            H3(0)


class PolityTest(unittest.TestCase):
    def test_code_is_normalized(self) -> None:
        self.assertEqual(Polity(" swe ").adm0_a3, "SWE")

    def test_empty_code_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            Polity("   ")

    def test_metadata_is_flattened_into_properties(self) -> None:
        polity = Polity("SWE", "Sweden", metadata={"continent": "Europe", "un_a3": "752"})

        properties = polity.properties()
        self.assertEqual(properties["adm0_a3"], "SWE")
        self.assertEqual(properties["name"], "Sweden")
        self.assertEqual(properties["continent"], "Europe")
        self.assertNotIn("metadata", properties)

    def test_denormalized_is_the_code(self) -> None:
        self.assertEqual(Polity("SWE").denormalized(), {"adm0_a3": "SWE"})


class FakeLookup:
    """Answers polity and cell lookups without Spark."""

    def __init__(self) -> None:
        """Start with an empty identifier log."""
        self.identifiers: list[dict[str, str | int | None]] = []

    def resolve_polity(self, **identifiers: str | int | None) -> dict[str, object]:
        self.identifiers.append(identifiers)
        return {
            "adm0_a3": "FRA",
            "name": "France\x00\x00",
            "iso_a2": "-99\x00",
            "iso_a3": "-99",
            "un_a3": "250\x00",
            "continent": "Europe",
        }

    def priogrids_for(self, adm0_a3: str) -> Iterator[Priogrid]:
        del adm0_a3
        return iter([Priogrid(1, lookup=self), Priogrid(2, lookup=self)])

    def h3_for(self, adm0_a3: str, resolution: int) -> Iterator[H3]:
        del adm0_a3
        return iter([H3.at(0.0, 0.0, resolution, lookup=self)])

    def priogrid_polity(self, gid: int) -> Polity | None:
        del gid
        return Polity("FRA", lookup=self)

    def h3_polity(self, index: int) -> Polity | None:
        del index
        return Polity("FRA", lookup=self)


class PolityIdentifierTest(unittest.TestCase):
    def test_iso_a3_resolves_through_the_lookup(self) -> None:
        lookup = FakeLookup()

        polity = Polity(iso_a3="FRA", lookup=lookup)

        self.assertEqual(polity.adm0_a3, "FRA")
        self.assertEqual(polity.name, "France")
        self.assertIsNone(polity.iso_a2)
        self.assertEqual(polity.un_m49, "250")
        self.assertEqual(polity.metadata["continent"], "Europe")
        self.assertEqual(
            lookup.identifiers, [{"iso_a2": None, "iso_a3": "FRA", "un_m49": None, "name": None}]
        )

    def test_sentinels_and_malformed_codes_are_rejected(self) -> None:
        cases: tuple[dict[str, Any], ...] = (
            {"adm0_a3": "-99"},
            {"adm0_a3": "FRA", "iso_a3": "-99"},
            {"adm0_a3": "FRA", "iso_a2": "-99"},
            {"adm0_a3": "FRA", "un_m49": "-099"},
            {"adm0_a3": "FRA", "iso_a3": "FRAA"},
        )
        for case in cases:
            with self.subTest(case=case), self.assertRaises(ValidationError):
                Polity(**case)

    def test_m49_is_zero_padded(self) -> None:
        self.assertEqual(Polity("FRA", un_m49=4).un_m49, "004")
        self.assertEqual(Polity("FRA", un_m49="250").un_m49, "250")

    def test_identifiers_are_stored_as_properties(self) -> None:
        polity = Polity("FRA", "France", iso_a2="FR", iso_a3="FRA", un_m49=250)

        properties = polity.properties()
        self.assertEqual(properties["iso_a2"], "FR")
        self.assertEqual(properties["iso_a3"], "FRA")
        self.assertEqual(properties["un_m49"], "250")
        self.assertEqual(polity.denormalized(), {"adm0_a3": "FRA"})


class PolityRelationTest(unittest.TestCase):
    def test_priogrids_yield_every_assigned_cell(self) -> None:
        polity = Polity("FRA", lookup=FakeLookup())

        cells = list(polity.priogrids)

        self.assertEqual([cell.gid for cell in cells], [1, 2])
        dominant = cells[0].polity
        assert dominant is not None
        self.assertEqual(dominant.adm0_a3, "FRA")

    def test_h3_yields_cells_at_the_requested_resolution(self) -> None:
        polity = Polity("FRA", lookup=FakeLookup())

        cells = list(polity.h3(4))

        self.assertEqual([cell.resolution for cell in cells], [4])
        dominant = cells[0].polity
        assert dominant is not None
        self.assertEqual(dominant.adm0_a3, "FRA")

    def test_out_of_range_resolution_is_rejected_before_the_lookup(self) -> None:
        with self.assertRaises(ValidationError):
            Polity("FRA", lookup=FakeLookup()).h3(7)

    def test_cell_polity_uses_the_injected_lookup(self) -> None:
        lookup = FakeLookup()

        priogrid = Priogrid(1, lookup=lookup).polity
        cell = H3.at(0.0, 0.0, 4, lookup=lookup).polity
        assert priogrid is not None and cell is not None
        self.assertEqual(priogrid.adm0_a3, "FRA")
        self.assertEqual(cell.adm0_a3, "FRA")
