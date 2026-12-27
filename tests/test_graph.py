"""Tests for the graph schema, writer and reader."""

from __future__ import annotations

import unittest
from collections.abc import Callable, Mapping
from functools import partialmethod
from typing import Any

from vordb.data import ImageData, Numeric
from vordb.errors import ConnectionError, IngestError, ValidationError
from vordb.graph.client import QueryResult
from vordb.graph.reader import GraphReader
from vordb.graph.schema import SchemaManager, statements
from vordb.graph.writer import GraphWriter
from vordb.space import Point, Polity, SpatialEntity
from vordb.time import Time


class FakeExecutor:
    """Records statements and answers queries from a fixed row list."""

    def __init__(
        self,
        rows: list[dict[str, Any]] | None = None,
        fail: Callable[[str], Exception | None] | None = None,
    ) -> None:
        """Keep the rows that reads answer with, and record every call."""
        self.rows = rows or []
        self.fail = fail
        self.calls: list[tuple[str, str, Mapping[str, Any] | None]] = []

    def _record(
        self,
        kind: str,
        statement: str,
        params: Mapping[str, Any] | None = None,
    ) -> QueryResult:
        self.calls.append((kind, statement, params))
        if self.fail is not None and (error := self.fail(statement)) is not None:
            raise error
        return QueryResult(rows=tuple(self.rows) if kind in {"query", "sql"} else ())

    query = partialmethod(_record, "query")
    command = partialmethod(_record, "command")
    sql = partialmethod(_record, "sql")


class Sample(Numeric):
    """A numeric record with a declared dataset."""

    dataset = "test_samples"


class Blob(ImageData):
    """An image record with a declared dataset."""

    dataset = "test_blobs"


def _commands(client: FakeExecutor) -> list[str]:
    """Return the statements a fake client received as writes."""
    return [statement for kind, statement, _ in client.calls if kind == "command"]


def _write_params(client: FakeExecutor) -> list[Mapping[str, Any] | None]:
    """Return the parameter mappings of the writes a fake client received."""
    return [params for kind, _, params in client.calls if kind == "command"]


def _write(client: FakeExecutor, space: SpatialEntity) -> list[str]:
    """Save one sample at a space and return the statements written."""
    GraphWriter(client).save(Sample(value=1.0, space=space))
    return _commands(client)


class SchemaTest(unittest.TestCase):
    def test_schema_declares_types_properties_and_indexes(self) -> None:
        text = list(statements())

        self.assertEqual(text[0], "CREATE VERTEX TYPE Data IF NOT EXISTS")
        for label in ("Point", "Priogrid", "H3Cell", "Polity"):
            self.assertIn(f"CREATE VERTEX TYPE {label} IF NOT EXISTS", text)
        self.assertIn("CREATE EDGE TYPE where IF NOT EXISTS", text)
        self.assertIn("CREATE EDGE TYPE located_in IF NOT EXISTS", text)
        self.assertIn("CREATE INDEX IF NOT EXISTS ON Data (identity_key) UNIQUE", text)
        self.assertIn("CREATE INDEX IF NOT EXISTS ON Point (lat, lon) UNIQUE", text)
        self.assertIn("CREATE INDEX IF NOT EXISTS ON H3Cell (h3_index) UNIQUE", text)
        self.assertIn("CREATE PROPERTY Data.month_id INTEGER", text)
        self.assertIn("CREATE PROPERTY Data.h3_r06 LONG", text)
        self.assertIn("CREATE PROPERTY Data.priogrid_gid INTEGER", text)
        self.assertIn("CREATE PROPERTY Polity.neighbours LIST", text)
        self.assertIn("CREATE PROPERTY Polity.neighbour_count INTEGER", text)
        self.assertNotIn("CREATE VERTEX TYPE Year IF NOT EXISTS", text)

    def test_ensure_tolerates_existing_properties(self) -> None:
        def fail(statement: str) -> Exception | None:
            if statement.startswith("CREATE PROPERTY"):
                return ConnectionError("ArcadeDB 400: Property already exists")
            return None

        client = FakeExecutor(fail=fail)

        count = SchemaManager(client).ensure()

        self.assertLess(count, len(list(statements())))
        self.assertEqual(len(client.calls), len(list(statements())) + 1)

    def test_ensure_skips_existing_properties_before_ddl(self) -> None:
        rows = [{"name": "Data", "properties": [{"name": "identity_key"}]}]
        client = FakeExecutor(rows=rows)

        count = SchemaManager(client).ensure()

        self.assertEqual(count, len(list(statements())) - 1)
        statements_sent = [statement for _, statement, _ in client.calls]
        self.assertNotIn("CREATE PROPERTY Data.identity_key STRING", statements_sent)
        self.assertEqual(statements_sent[0], "SELECT FROM schema:types")

    def test_ensure_propagates_other_errors(self) -> None:
        client = FakeExecutor(fail=lambda _: ConnectionError("ArcadeDB 500: boom"))

        with self.assertRaises(ConnectionError):
            SchemaManager(client).ensure()

    def test_ensure_runs_every_statement(self) -> None:
        client = FakeExecutor()

        count = SchemaManager(client).ensure()

        self.assertEqual(count, len(list(statements())))
        self.assertTrue(all(call[0] == "sql" for call in client.calls))


class WriterTest(unittest.TestCase):
    def test_writer_classifies_by_identity_and_hash(self) -> None:
        record = Sample(value=1.0, space=Point(0.0, 0.0))
        cases: tuple[tuple[list[dict[str, Any]], str], ...] = (
            ([], "inserted"),
            ([{"hash": record.hash_value}], "skipped"),
            ([{"hash": "stale"}], "updated"),
        )

        for rows, expected in cases:
            with self.subTest(expected=expected):
                client = FakeExecutor(rows=rows)
                self.assertEqual(GraphWriter(client).save(record), expected)
                if expected == "skipped":
                    self.assertEqual([kind for kind, _, _ in client.calls], ["query"])

    def test_data_upsert_carries_the_key_and_properties(self) -> None:
        client = FakeExecutor()
        record = Sample(value=1.0, space=Point(0.0, 0.0), time=Time(year=2020))

        GraphWriter(client).save(record)

        params = _write_params(client)[0] or {}
        self.assertEqual(params["key"], record.identity_key)
        self.assertEqual(params["props"]["hash_value"], record.hash_value)
        self.assertEqual(params["props"]["year_id"], 2020)

    def test_space_anchors_write_their_edges(self) -> None:
        point_writes = _write(FakeExecutor(), Point(0.0, 0.0))
        self.assertTrue(any("Priogrid" in text for text in point_writes))
        self.assertTrue(any("H3Cell" in text for text in point_writes))
        self.assertTrue(any("[:located_in]" in text for text in point_writes))

        polity_writes = _write(FakeExecutor(), Polity("SWE"))
        self.assertTrue(any("Polity {adm0_a3" in text for text in polity_writes))

    def test_point_upsert_precedes_its_cell_links(self) -> None:
        commands = _write(FakeExecutor(), Point(0.0, 0.0))

        point = commands.index("MERGE (p:Point {lat: $lat, lon: $lon})")
        priogrid = next(
            index
            for index, statement in enumerate(commands)
            if "MERGE (p)-[:located_in]->(g)" in statement
        )
        h3 = next(
            index
            for index, statement in enumerate(commands)
            if "MERGE (p)-[:located_in]->(h)" in statement
        )

        self.assertLess(point, priogrid)
        self.assertLess(point, h3)

    def test_binary_values_are_refused(self) -> None:
        record = Blob(value=b"image", space=Point(0.0, 0.0))

        with self.assertRaises(IngestError):
            GraphWriter(FakeExecutor()).save(record)

    def test_batch_report_counts_each_outcome(self) -> None:
        record = Sample(value=1.0, space=Point(0.0, 0.0))
        client = FakeExecutor(rows=[{"hash": record.hash_value}])

        report = GraphWriter(client).save_many([record])

        self.assertEqual(report.skipped, 1)
        self.assertEqual(report.inserted, 0)


class ReaderTest(unittest.TestCase):
    def test_invalid_reads_are_rejected(self) -> None:
        reader = GraphReader(FakeExecutor())

        with self.assertRaises(ValidationError):
            reader.data(mystery=1)
        with self.assertRaises(ValidationError):
            reader.data(limit=0)

    def test_filters_become_bound_parameters(self) -> None:
        client = FakeExecutor(rows=[{"d": {"identity_key": "x"}}])

        rows = GraphReader(client).data(month_id=485, limit=5)

        self.assertEqual(len(rows), 1)
        statement, params = client.calls[0][1], client.calls[0][2] or {}
        self.assertIn("d.month_id = $month_id", statement)
        self.assertEqual(params["month_id"], 485)
        self.assertEqual(params["limit"], 5)

    def test_missing_identity_returns_none(self) -> None:
        self.assertIsNone(GraphReader(FakeExecutor()).by_identity("absent"))

    def test_empty_identity_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            GraphReader(FakeExecutor()).by_identity("")
