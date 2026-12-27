"""Tests for the base retriever's time panels and the metadata SQL."""

from __future__ import annotations

import inspect
import unittest
from typing import Any, cast

from pandera.errors import SchemaError

from vordb.errors import ValidationError
from vordb.retrievers import schemas
from vordb.retrievers.base import BaseRetriever
from vordb.retrievers.metadata import MetadataRetriever
from vordb.time import Time


class FakeFrame:
    """Record joins and stand in for a Spark DataFrame."""

    def __init__(self, label: str) -> None:
        """Keep a label and start with no time join."""
        self.label = label
        self.crossed: FakeFrame | None = None

    def crossJoin(self, other: FakeFrame) -> FakeFrame:
        """Record the time panel and return self."""
        self.crossed = other
        return self


class ScriptedSpark:
    """Answer SQL and DataFrame construction without Spark."""

    def __init__(self) -> None:
        """Start with empty statement and time-row logs."""
        self.statements: list[str] = []
        self.time_rows: list[dict[str, Any]] = []

    def sql(self, statement: str) -> FakeFrame:
        """Record the SQL and return a stand-in frame."""
        self.statements.append(statement)
        return FakeFrame(statement)

    def createDataFrame(self, rows: Any, schema: Any = None) -> FakeFrame:
        """Record the time rows and return a stand-in frame."""
        del schema
        self.time_rows = list(rows)
        return FakeFrame("time")


class RejectingSchema:
    """Raise a Pandera failure without a live Spark session."""

    name = "rejecting"

    def validate(self, frame: Any, *, lazy: bool) -> Any:
        """Always fail, regardless of the frame."""
        del lazy
        raise SchemaError(self, frame, "frame does not match")  # type: ignore[no-untyped-call]


class TimePanelTest(unittest.TestCase):
    def test_month_rows_use_month_id(self) -> None:
        rows = BaseRetriever.time_rows(Time(year=2024, month=1), Time(year=2024, month=2))

        self.assertEqual([row["month_id"] for row in rows], [529, 530])
        self.assertEqual({row["precision"] for row in rows}, {"month"})
        self.assertEqual({row["year_id"] for row in rows}, {2024})

    def test_year_rows_use_year_id(self) -> None:
        rows = BaseRetriever.time_rows(Time(year=2020), Time(year=2022))

        self.assertEqual([row["year_id"] for row in rows], [2020, 2021, 2022])
        self.assertEqual(BaseRetriever.time_key(Time(year=2020), Time(year=2022)), "year_id")

    def test_week_rows_use_week_id(self) -> None:
        rows = BaseRetriever.time_rows(Time(week=(2024, 1)), Time(week=(2024, 2)))

        self.assertEqual([row["week_id"] for row in rows], [2297, 2298])
        self.assertEqual(
            BaseRetriever.time_key(Time(week=(2024, 1)), Time(week=(2024, 1))), "week_id"
        )

    def test_day_rows_use_day_id(self) -> None:
        rows = BaseRetriever.time_rows(
            Time(year=2024, month=1, day=1), Time(year=2024, month=1, day=2)
        )

        self.assertEqual([row["day_id"] for row in rows], [16072, 16073])
        self.assertEqual(
            BaseRetriever.time_key(
                Time(year=2024, month=1, day=1), Time(year=2024, month=1, day=2)
            ),
            "day_id",
        )

    def test_mixed_precisions_are_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            BaseRetriever.time_rows(Time(year=2024), Time(year=2024, month=2))

    def test_reversed_range_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            BaseRetriever.time_rows(Time(year=2024, month=2), Time(year=2024, month=1))


class PanderaSchemaTest(unittest.TestCase):
    def test_dataframe_methods_have_current_schema_tables(self) -> None:
        expected = {
            "polities": schemas.POLITIES_DOC_SCHEMA,
            "un_m49": schemas.UN_M49_SCHEMA,
            "priogrids": schemas.PRIOGRIDS_SCHEMA,
            "h3_cells": schemas.H3_CELLS_SCHEMA,
            "priogrid_polity_assignments": schemas.PRIOGRID_PANEL_DOC_SCHEMA,
            "h3_polity_assignments": schemas.H3_PANEL_DOC_SCHEMA,
            "polity_priogrids": schemas.POLITY_PRIOGRID_DOC_SCHEMA,
            "polity_h3": schemas.POLITY_H3_DOC_SCHEMA,
            "polity_neighbours": schemas.NEIGHBOURS_DOC_SCHEMA,
        }
        for name, schema in expected.items():
            with self.subTest(method=name):
                doc = inspect.getdoc(getattr(MetadataRetriever, name))
                self.assertIsNotNone(doc)
                assert doc is not None
                self.assertIn("Columns:", doc)
                self.assertIn(schemas.schema_doc(schema), doc)

    def test_checked_wraps_schema_failures(self) -> None:
        retriever = BaseRetriever(ScriptedSpark(), catalog="vordb")

        with self.assertRaises(ValidationError) as raised:
            retriever.checked(cast(Any, FakeFrame("frame")), cast(Any, RejectingSchema()))

        self.assertIn("rejecting", str(raised.exception))

    def test_checked_can_be_disabled(self) -> None:
        retriever = BaseRetriever(ScriptedSpark(), catalog="vordb", validate=False)
        frame = FakeFrame("frame")

        self.assertIs(retriever.checked(cast(Any, frame), cast(Any, RejectingSchema())), frame)

    def test_every_pandera_column_has_a_description(self) -> None:
        for schema in (
            schemas.POLITIES_SCHEMA,
            schemas.PRIOGRIDS_SCHEMA,
            schemas.H3_CELLS_SCHEMA,
            schemas.PRIOGRID_PANEL_DOC_SCHEMA,
            schemas.H3_PANEL_DOC_SCHEMA,
            schemas.NEIGHBOURS_DOC_SCHEMA,
        ):
            for column in schema.columns.values():
                self.assertTrue(column.description, column)


class MetadataSqlTest(unittest.TestCase):
    def _retriever(self) -> tuple[MetadataRetriever, ScriptedSpark]:
        spark = ScriptedSpark()
        return MetadataRetriever(spark, catalog="vordb", validate=False), spark

    def test_polities_join_the_neighbour_table(self) -> None:
        retriever, spark = self._retriever()

        retriever.polities()

        sql = spark.statements[0]
        self.assertIn("vordb.metadata.polities", sql)
        self.assertIn("vordb.metadata.polity_neighbours", sql)
        self.assertIn("sort_array(collect_list(neighbour))", sql)
        self.assertIn("neighbour_count", sql)

    def test_polities_can_skip_neighbours(self) -> None:
        retriever, spark = self._retriever()

        retriever.polities(with_neighbours=False)

        self.assertEqual(spark.statements, ["SELECT * FROM vordb.metadata.polities"])

    def test_priogrids_are_generated_arithmetically(self) -> None:
        retriever, spark = self._retriever()

        retriever.priogrids()

        sql = spark.statements[0]
        self.assertIn("range(1, 259201)", sql)
        self.assertIn("ST_PolygonFromEnvelope", sql)
        self.assertIn("centroid_lat", sql)

    def test_priogrid_panel_is_full_domain_and_time_joined(self) -> None:
        retriever, spark = self._retriever()

        frame = retriever.priogrid_polity_assignments(
            Time(year=2024, month=1), Time(year=2024, month=2)
        )

        sql = spark.statements[0]
        self.assertIn("vordb.metadata.polity_priogrid", sql)
        self.assertIn("range(1, 259201)", sql)
        self.assertIn("LEFT JOIN", sql)
        self.assertIn("is_dominant", sql)
        self.assertIn("coalesce(a.share, 1.0)", sql)
        self.assertEqual(len(spark.time_rows), 2)
        self.assertIsNotNone(frame.crossed)
        self.assertEqual(frame.crossed.label, "time")

    def test_priogrid_panel_can_drop_unassigned_cells(self) -> None:
        retriever, spark = self._retriever()

        retriever.priogrid_polity_assignments(
            Time(year=2024, month=1),
            Time(year=2024, month=1),
            include_unassigned=False,
        )

        self.assertIn("JOIN (SELECT", spark.statements[0])
        self.assertNotIn("LEFT JOIN", spark.statements[0])

    def test_h3_panel_uses_the_resolution_tables(self) -> None:
        retriever, spark = self._retriever()

        retriever.h3_polity_assignments(4, Time(year=2024, month=1), Time(year=2024, month=1))

        sql = spark.statements[0]
        self.assertIn("vordb.metadata.h3_cells_r04", sql)
        self.assertIn("vordb.metadata.polity_h3_r04", sql)
        self.assertIn("is_dominant", sql)

    def test_polity_panels_filter_and_normalize_the_code(self) -> None:
        retriever, spark = self._retriever()

        retriever.polity_priogrids("nor", Time(year=2024), Time(year=2024))
        retriever.polity_h3("nor", 0, Time(year=2024), Time(year=2024))

        self.assertIn("adm0_a3 = 'NOR'", spark.statements[0])
        self.assertIn("adm0_a3 = 'NOR'", spark.statements[1])
        self.assertIn("is_dominant", spark.statements[0])

    def test_neighbours_filter_and_time_join(self) -> None:
        retriever, spark = self._retriever()

        retriever.polity_neighbours("NOR")
        retriever.polity_neighbours("NOR", Time(year=2024), Time(year=2024))

        self.assertIn("polity = 'NOR' OR neighbour = 'NOR'", spark.statements[0])
        self.assertIn("WHERE polity = 'NOR' OR neighbour = 'NOR'", spark.statements[1])
        self.assertEqual(len(spark.time_rows), 1)

    def test_neighbours_need_both_time_anchors(self) -> None:
        retriever, _ = self._retriever()

        with self.assertRaises(ValidationError):
            retriever.polity_neighbours(start=Time(year=2024))

    def test_out_of_range_resolution_is_rejected(self) -> None:
        retriever, _ = self._retriever()

        with self.assertRaises(ValidationError):
            retriever.h3_polity_assignments(7, Time(year=2024), Time(year=2024))
