"""Tests for Iceberg-backed polity lookups and cell pagination."""

from __future__ import annotations

import re
import unittest
from collections.abc import Callable
from typing import Any

from vordb.errors import ValidationError
from vordb.metadata.index import MetadataIndex
from vordb.space import H3, Priogrid


def _paged_handler(column: str, pages: dict[int, list[int]]) -> Callable[[str], list[FakeRow]]:
    """Return a handler that answers keyset pages for one column."""

    def handler(statement: str) -> list[FakeRow]:
        match = re.search(rf"{column} > (\d+)", statement)
        assert match is not None
        last = int(match.group(1))
        return [FakeRow({column: value}) for value in pages[last]]

    return handler


class FakeRow(dict[str, Any]):
    """A Spark row stand-in that supports names and positions."""

    def __getitem__(self, key: str | int) -> Any:
        """Return a column by name or position."""
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


class FakeFrame:
    def __init__(self, rows: list[FakeRow]) -> None:
        """Keep the rows the statement returned."""
        self._rows = rows

    def collect(self) -> list[FakeRow]:
        """Return the rows."""
        return self._rows


class ScriptedSpark:
    """Answer each statement with rows from a handler and record the SQL."""

    def __init__(self, handler: Callable[[str], list[FakeRow]]) -> None:
        """Keep the handler and start with an empty statement log."""
        self._handler = handler
        self.statements: list[str] = []

    def sql(self, statement: str) -> FakeFrame:
        """Record the statement and return the handler's rows."""
        self.statements.append(statement)
        return FakeFrame(self._handler(statement))

    def createDataFrame(self, rows: Any, schema: Any = None) -> Any:
        """Reject data-frame creation; this double only reads."""
        del rows, schema
        raise AssertionError("ScriptedSpark only answers SQL reads")


def _polity_row() -> FakeRow:
    return FakeRow(
        {
            "adm0_a3": "FRA",
            "name": "France",
            "iso_a2": "-99",
            "iso_a3": "-99",
            "un_a3": "250",
            "iso_a3_eh": "FRA",
            "continent": "Europe",
        }
    )


class PolityLookupTest(unittest.TestCase):
    def _index(self, rows: list[FakeRow]) -> tuple[MetadataIndex, ScriptedSpark]:
        spark = ScriptedSpark(lambda _statement: rows)
        return MetadataIndex(spark, catalog="vordb"), spark

    def test_iso_a3_matches_eh_first_and_hydrates_identifiers(self) -> None:
        index, spark = self._index([_polity_row()])

        polity = index.polity(iso_a3="fra")

        self.assertEqual(polity.adm0_a3, "FRA")
        self.assertEqual(polity.iso_a2, None)
        self.assertEqual(polity.iso_a3, "FRA")
        self.assertEqual(polity.un_m49, "250")
        self.assertEqual(polity.metadata["continent"], "Europe")
        self.assertIn("p.iso_a3_eh = 'FRA'", spark.statements[0])

    def test_iso_a2_and_name_are_matched(self) -> None:
        index, spark = self._index([_polity_row()])

        index.polity(iso_a2="fr")
        index.polity(name="France")

        self.assertIn("p.iso_a2_eh = 'FR'", spark.statements[0])
        self.assertIn("lower(p.name) = lower('France')", spark.statements[1])

    def test_un_m49_joins_the_code_table(self) -> None:
        index, spark = self._index([_polity_row()])

        index.polity(un_m49=250)

        self.assertIn("LEFT JOIN vordb.metadata.un_m49 m", spark.statements[0])
        self.assertIn("m.m49_code = '250'", spark.statements[0])

    def test_invalid_codes_are_rejected_before_the_query(self) -> None:
        index, spark = self._index([_polity_row()])

        for identifier in ({"iso_a3": "-99"}, {"iso_a2": "-99"}, {"un_m49": "-099"}):
            with self.subTest(identifier=identifier), self.assertRaises(ValidationError):
                index.polity(**identifier)

        self.assertEqual(spark.statements, [])

    def test_no_identifier_is_rejected(self) -> None:
        index, spark = self._index([_polity_row()])

        with self.assertRaises(ValidationError):
            index.polity()

        self.assertEqual(spark.statements, [])

    def test_missing_match_is_reported(self) -> None:
        index, _ = self._index([])

        with self.assertRaises(ValidationError):
            index.polity(name="Atlantis")

    def test_ambiguous_match_is_reported(self) -> None:
        second = _polity_row()
        second["adm0_a3"] = "FXX"
        index, _ = self._index([_polity_row(), second])

        with self.assertRaises(ValidationError) as raised:
            index.polity(name="France")

        self.assertIn("FRA", str(raised.exception))
        self.assertIn("FXX", str(raised.exception))

    def test_sovereign_wins_over_a_dependency_sharing_its_iso_code(self) -> None:
        dependency = _polity_row()
        dependency["adm0_a3"] = "CLP"
        dependency["name"] = "Clipperton Island"
        dependency["type"] = "Dependency"
        sovereign = _polity_row()
        sovereign["type"] = "Sovereign country"
        index, _ = self._index([dependency, sovereign])

        polity = index.polity(iso_a3="FRA")

        self.assertEqual(polity.adm0_a3, "FRA")


class CellPaginationTest(unittest.TestCase):
    def test_priogrids_page_by_gid(self) -> None:
        pages = {0: [1, 2], 2: [3], 3: []}

        spark = ScriptedSpark(_paged_handler("gid", pages))
        index = MetadataIndex(spark, page_size=2)

        cells = list(index.priogrids_for("fra"))

        self.assertEqual([cell.gid for cell in cells], [1, 2, 3])
        self.assertIsInstance(cells[0], Priogrid)
        self.assertEqual(len(spark.statements), 2)
        self.assertIn("adm0_a3 = 'FRA'", spark.statements[0])

    def test_h3_cells_page_by_index(self) -> None:
        first = H3.at(0.0, 0.0, 4).index
        second = H3.at(10.0, 10.0, 4).index
        pages = {0: [first], first: [second], second: []}

        spark = ScriptedSpark(_paged_handler("h3_index", pages))
        index = MetadataIndex(spark, page_size=1)

        cells = list(index.h3_for("FRA", 4))

        self.assertEqual([cell.index for cell in cells], [first, second])
        self.assertIn("metadata.polity_h3_r04", spark.statements[0])

    def test_invalid_resolution_is_rejected_before_the_query(self) -> None:
        spark = ScriptedSpark(lambda _statement: [])
        index = MetadataIndex(spark)

        with self.assertRaises(ValidationError):
            list(index.h3_for("FRA", 7))

        self.assertEqual(spark.statements, [])


class CellPolityTest(unittest.TestCase):
    def _index(self) -> tuple[MetadataIndex, ScriptedSpark]:
        def handler(statement: str) -> list[FakeRow]:
            if "polity_priogrid" in statement or "polity_h3_r04" in statement:
                return [FakeRow({"adm0_a3": "FRA"})]
            return [_polity_row()]

        spark = ScriptedSpark(handler)
        return MetadataIndex(spark), spark

    def test_priogrid_returns_the_dominant_polity(self) -> None:
        index, spark = self._index()

        polity = Priogrid(5, lookup=index).polity

        assert polity is not None
        self.assertEqual(polity.adm0_a3, "FRA")
        self.assertIn("is_dominant", spark.statements[0])

    def test_h3_returns_the_dominant_polity(self) -> None:
        index, spark = self._index()
        cell = H3.at(0.0, 0.0, 4, lookup=index)

        polity = cell.polity

        assert polity is not None
        self.assertEqual(polity.adm0_a3, "FRA")
        self.assertIn("metadata.polity_h3_r04", spark.statements[0])

    def test_unassigned_cell_returns_none(self) -> None:
        index = MetadataIndex(ScriptedSpark(lambda _statement: []))

        self.assertIsNone(Priogrid(5, lookup=index).polity)
