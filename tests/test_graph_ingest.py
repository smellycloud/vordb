"""Tests for the bulk spatial-vertex and polity-edge ingesters."""

from __future__ import annotations

import unittest
from collections.abc import Callable, Mapping
from typing import Any
from unittest.mock import patch

from vordb.errors import ValidationError
from vordb.graph.client import QueryResult
from vordb.graph.ingest import GraphIngester, _h3_buckets
from vordb.space import Priogrid


class FakeFrame:
    """Answer ``collect`` and ``toLocalIterator`` with fixed rows."""

    def __init__(self, rows: list[Any] | None = None, stream: list[Any] | None = None) -> None:
        """Keep the collected rows and the streamed rows."""
        self._rows = rows or []
        self._stream = stream or []

    def collect(self) -> list[Any]:
        """Return the collected rows, falling back to the scripted stream."""
        return self._rows or list(self._stream)

    def toLocalIterator(self) -> Any:
        """Return the streamed rows."""
        return iter(self._stream)


class ScriptedSpark:
    """Answer each SQL statement from a handler."""

    def __init__(self, handler: Callable[[str], FakeFrame]) -> None:
        """Keep the statement handler."""
        self._handler = handler
        self.statements: list[str] = []

    def sql(self, statement: str) -> FakeFrame:
        """Record the statement and answer it."""
        self.statements.append(statement)
        return self._handler(statement)

    def createDataFrame(self, rows: Any, schema: Any = None) -> Any:
        """Reject data-frame creation; this double only reads."""
        del rows, schema
        raise AssertionError("ScriptedSpark only answers SQL reads")


class RecordingClient:
    """Record graph commands and answer the polity-existence check."""

    def __init__(self, polities: int = 1) -> None:
        """Start with an empty call log and a polity count."""
        self.calls: list[tuple[str, Mapping[str, Any] | None]] = []
        self.polities = polities

    def command(self, statement: str, params: Mapping[str, Any] | None = None) -> QueryResult:
        """Record one write."""
        self.calls.append((statement, params))
        return QueryResult()

    def query(self, cypher: str, params: Mapping[str, Any] | None = None) -> QueryResult:
        """Answer the ``Polity`` count and nothing else."""
        del params
        if "MATCH (p:Polity)" in cypher and "count(*)" in cypher:
            return QueryResult(rows=({"n": self.polities},))
        return QueryResult()

    def sql(self, statement: str, params: Mapping[str, Any] | None = None) -> QueryResult:
        """Record one SQL write or read."""
        self.calls.append((statement, params))
        return QueryResult()


def _row_counts(client: RecordingClient) -> list[int]:
    counts: list[int] = []
    for _, params in client.calls:
        if params is None:
            continue
        counts.append(len(params["rows"]))
    return counts


def _first_row(client: RecordingClient) -> dict[str, Any]:
    params = client.calls[0][1]
    assert params is not None
    row = params["rows"][0]
    assert isinstance(row, Mapping)
    return dict(row)


def _edge_row(**overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "adm0_a3": "FRA",
        "share": 0.75,
        "is_dominant": True,
        "overlap_area_km2": 1234.5,
    }
    row.update(overrides)
    return row


class PolityIngestTest(unittest.TestCase):
    def test_polity_rows_are_mapped_and_written(self) -> None:
        client = RecordingClient()
        row = {
            "adm0_a3": "FRA",
            "name": "France",
            "un_a3": "250",
            "iso_a3": "-99",
            "iso_a3_eh": "FRA",
            "area_km2": 551695.0,
            "neighbours": ["BEL", "DEU"],
            "neighbour_count": 2,
        }
        spark = ScriptedSpark(lambda _statement: FakeFrame([row]))

        results = GraphIngester(client, spark).ingest_polities()

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].kind, "polities")
        self.assertEqual(results[0].count, 1)
        statement, params = client.calls[0]
        self.assertIn("MERGE (n:Polity", statement)
        props = params["rows"][0]  # type: ignore[index]
        self.assertEqual(props["adm0_a3"], "FRA")
        self.assertEqual(props["un_m49"], "250")
        self.assertEqual(props["iso_a3_eh"], "FRA")
        self.assertEqual(props["neighbours"], ["BEL", "DEU"])
        self.assertEqual(props["neighbour_count"], 2)
        self.assertIn("polity_neighbours", " ".join(spark.statements))
        self.assertNotIn("iso_a3", props)
        self.assertNotIn("un_a3", props)

    def test_polities_need_spark(self) -> None:
        with self.assertRaises(ValidationError):
            GraphIngester(RecordingClient()).ingest_polities()

    def test_empty_polities_add_the_build_hint(self) -> None:
        spark = ScriptedSpark(lambda _statement: FakeFrame([]))

        with self.assertRaises(ValidationError) as raised:
            GraphIngester(RecordingClient(), spark).ingest_polities()

        self.assertIn("vordb metadata download", str(raised.exception))

    def test_missing_polities_table_adds_the_build_hint(self) -> None:
        def handler(statement: str) -> FakeFrame:
            del statement
            raise RuntimeError("[TABLE_OR_VIEW_NOT_FOUND] metadata.polities")

        with self.assertRaises(ValidationError) as raised:
            GraphIngester(RecordingClient(), ScriptedSpark(handler)).ingest_polities()

        self.assertIn("vordb metadata build polities", str(raised.exception))


class PriogridIngestTest(unittest.TestCase):
    def _spark(self, total: int = 1, fail: bool = False) -> ScriptedSpark:
        def handler(statement: str) -> FakeFrame:
            if fail:
                raise RuntimeError("[TABLE_OR_VIEW_NOT_FOUND] metadata.polity_priogrid")
            if statement.startswith("SELECT count(*)"):
                return FakeFrame([[total]])
            if "FROM vordb.metadata.polity_priogrid" in statement:
                return FakeFrame(stream=[_edge_row(gid=199805)])
            return FakeFrame()

        return ScriptedSpark(handler)

    def test_vertices_and_dominant_edges_are_written(self) -> None:
        client = RecordingClient(polities=1)

        with patch.object(Priogrid, "cell_count", 5):
            results = GraphIngester(client, self._spark(), batch_size=2).ingest_priogrid()

        self.assertEqual([result.kind for result in results], ["priogrid", "polity_priogrid"])
        self.assertEqual(results[0].count, 5)
        self.assertEqual(results[1].count, 1)
        self.assertEqual(results[1].unit, "edges")
        self.assertEqual(len(client.calls), 5)
        self.assertEqual(_row_counts(client), [2, 2, 1, 1])
        edge_calls = [call for call in client.calls if "CREATE" in call[0]]
        self.assertEqual(len(edge_calls), 1)
        self.assertIn("DELETE r", client.calls[-2][0])
        self.assertEqual(_first_row(client)["gid"], 1)

    def test_grid_ingest_requires_polities(self) -> None:
        with self.assertRaises(ValidationError) as raised:
            GraphIngester(RecordingClient(polities=0), self._spark()).ingest_priogrid()

        self.assertIn("vordb graph ingest polities", str(raised.exception))

    def test_empty_assignments_add_the_build_hint(self) -> None:
        with self.assertRaises(ValidationError) as raised:
            GraphIngester(RecordingClient(), self._spark(total=0)).ingest_priogrid()

        self.assertIn("vordb metadata build priogrid", str(raised.exception))

    def test_missing_table_adds_the_build_hint(self) -> None:
        with self.assertRaises(ValidationError) as raised:
            GraphIngester(RecordingClient(), self._spark(fail=True)).ingest_priogrid()

        self.assertIn("vordb metadata build priogrid", str(raised.exception))

    def test_batch_sizes_must_be_positive(self) -> None:
        for field in ("batch_size", "edge_batch_size"):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                GraphIngester(RecordingClient(), **{field: 0})  # type: ignore[arg-type]


class H3ChunkTest(unittest.TestCase):
    def test_buckets_keep_each_action_under_the_result_cap(self) -> None:
        cases = (
            (3, 1),
            (1_000_000, 1),
            (1_000_001, 2),
            (14_117_882, 15),
        )
        for total, expected in cases:
            with self.subTest(total=total):
                self.assertEqual(_h3_buckets(total), expected)


class H3IngestTest(unittest.TestCase):
    def _spark(self, domain: int = 3, edges: int = 2, fail: bool = False) -> ScriptedSpark:
        def handler(statement: str) -> FakeFrame:
            if fail:
                raise RuntimeError("[TABLE_OR_VIEW_NOT_FOUND] metadata.h3_cells_r04")
            if statement.startswith("SELECT count(*)"):
                return (
                    FakeFrame([[domain]]) if "h3_cells_r04" in statement else FakeFrame([[edges]])
                )
            if "FROM vordb.metadata.h3_cells_r04" in statement:
                return FakeFrame(
                    stream=[
                        {
                            "h3_index": 1,
                            "resolution": 4,
                            "centroid_lat": 1.0,
                            "centroid_lon": 2.0,
                            "geometry": "POLYGON ((0 0, 0 1, 1 1, 0 0))",
                        },
                        {
                            "h3_index": 2,
                            "resolution": 4,
                            "centroid_lat": 3.0,
                            "centroid_lon": 4.0,
                            "geometry": "POLYGON ((1 1, 1 2, 2 2, 1 1))",
                        },
                        {
                            "h3_index": 3,
                            "resolution": 4,
                            "centroid_lat": 5.0,
                            "centroid_lon": 6.0,
                            "geometry": "POLYGON ((2 2, 2 3, 3 3, 2 2))",
                        },
                    ]
                )
            return FakeFrame(
                stream=[
                    _edge_row(h3_index=1, resolution=4),
                    _edge_row(h3_index=2, resolution=4),
                ]
            )

        return ScriptedSpark(handler)

    def test_domain_and_dominant_edges_are_written(self) -> None:
        client = RecordingClient(polities=1)
        spark = self._spark()

        results = GraphIngester(client, spark, batch_size=2).ingest_h3(4)

        self.assertEqual([result.kind for result in results], ["h3", "polity_h3"])
        self.assertEqual(results[0].count, 3)
        self.assertEqual(results[0].resolution, 4)
        self.assertEqual(results[1].count, 2)
        self.assertEqual(results[1].unit, "edges")
        self.assertIn("metadata.h3_cells_r04", " ".join(spark.statements))
        self.assertIn("ST_H3ToGeom", " ".join(spark.statements))
        first = _first_row(client)
        self.assertEqual(first["centroid_lat"], 1.0)
        self.assertIn("POLYGON", str(first["geometry"]))
        edge_sql = [statement for statement in spark.statements if "polity_h3_r04" in statement]
        self.assertTrue(all("is_dominant" in statement for statement in edge_sql))

    def test_edges_only_skips_the_cell_rewrite(self) -> None:
        client = RecordingClient(polities=1)
        spark = self._spark()

        result = GraphIngester(client, spark, batch_size=2).ingest_h3_edges(4)

        self.assertEqual(result.kind, "polity_h3")
        self.assertEqual(result.count, 2)
        self.assertFalse(any("ST_H3ToGeom" in statement for statement in spark.statements))
        self.assertFalse(any("MERGE (n:H3Cell" in statement for statement, _ in client.calls))
        self.assertTrue(any("DELETE FROM located_in" in statement for statement, _ in client.calls))

    def test_grid_ingest_requires_polities(self) -> None:
        with self.assertRaises(ValidationError) as raised:
            GraphIngester(RecordingClient(polities=0), self._spark()).ingest_h3(4)

        self.assertIn("vordb graph ingest polities", str(raised.exception))

    def test_empty_domain_adds_the_build_hint(self) -> None:
        with self.assertRaises(ValidationError) as raised:
            GraphIngester(RecordingClient(), self._spark(domain=0)).ingest_h3(4)

        self.assertIn("vordb metadata build h3 --resolution 4", str(raised.exception))

    def test_empty_assignments_add_the_build_hint(self) -> None:
        with self.assertRaises(ValidationError) as raised:
            GraphIngester(RecordingClient(), self._spark(domain=3, edges=0)).ingest_h3(4)

        self.assertIn("vordb metadata build h3 --resolution 4", str(raised.exception))

    def test_missing_table_adds_the_build_hint(self) -> None:
        with self.assertRaises(ValidationError) as raised:
            GraphIngester(RecordingClient(), self._spark(fail=True)).ingest_h3(4)

        self.assertIn("vordb metadata build h3", str(raised.exception))

    def test_out_of_range_resolution_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            GraphIngester(RecordingClient()).ingest_h3(7)
