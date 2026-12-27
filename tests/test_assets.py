"""Tests for assets, anchors and the asset writer."""

from __future__ import annotations

import unittest
from collections.abc import Mapping
from typing import Any

from vordb.assets import SpatialAsset
from vordb.errors import ValidationError
from vordb.graph.asset_writer import AssetAnchor, AssetWriter
from vordb.graph.client import QueryResult


def _asset(feature_count: int = 1) -> SpatialAsset:
    return SpatialAsset(
        asset_id="osm-de-2026-12-01",
        bbox=(5.8, 47.2, 15.1, 55.1),
        data={
            "uri": "s3a://vordb/io/osm/de/germany.osm.pbf",
            "format": "osm.pbf",
            "sha256": "0" * 64,
            "feature_count": feature_count,
        },
    )


class SpatialAssetTest(unittest.TestCase):
    def test_bbox_is_validated_and_stored(self) -> None:
        asset = _asset()
        self.assertEqual(asset.bbox, (5.8, 47.2, 15.1, 55.1))
        properties = asset.to_properties()
        self.assertEqual(properties["min_lon"], 5.8)
        self.assertEqual(properties["max_lat"], 55.1)
        self.assertEqual(properties["asset_id"], "osm-de-2026-12-01")

    def test_bad_bbox_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            SpatialAsset(asset_id="x", bbox=(1.0, 2.0, 3.0), data={"uri": "u"})
        with self.assertRaises(ValidationError):
            SpatialAsset(asset_id="x", bbox=(10.0, 0.0, 5.0, 1.0), data={"uri": "u"})

    def test_hash_tracks_content_not_identity(self) -> None:
        first = _asset(1)
        second = _asset(2)
        self.assertEqual(first.identity_key, second.identity_key)
        self.assertNotEqual(first.hash_value, second.hash_value)


class AnchorTest(unittest.TestCase):
    def test_h3_requires_resolution(self) -> None:
        with self.assertRaises(ValidationError):
            AssetAnchor("h3", 123)

    def test_share_is_bounded(self) -> None:
        with self.assertRaises(ValidationError):
            AssetAnchor("polity", "DEU", share=1.01)


class FakeClient:
    def __init__(self) -> None:
        """Start with no stored assets."""
        self.rows: dict[str, dict[str, Any]] = {}
        self.calls: list[tuple[str, Mapping[str, Any] | None]] = []

    def query(self, cypher: str, params: Mapping[str, Any] | None = None) -> QueryResult:
        del cypher
        assert params is not None
        rows = tuple(
            {
                "key": key,
                "hash": self.rows[key]["hash_value"],
                "anchor_hash": self.rows[key].get("anchor_hash", ""),
            }
            for key in params["keys"]
            if key in self.rows
        )
        return QueryResult(rows=rows)

    def command(self, cypher: str, params: Mapping[str, Any] | None = None) -> QueryResult:
        self.calls.append((cypher, params))
        if "MERGE (a:SpatialAsset" in cypher and params is not None:
            for row in params["rows"]:
                self.rows[row["identity_key"]] = dict(row)
        return QueryResult()

    def sql(self, statement: str, params: Mapping[str, Any] | None = None) -> QueryResult:
        del statement, params
        return QueryResult()


class AssetWriterTest(unittest.TestCase):
    def _anchors(self) -> list[AssetAnchor]:
        return [
            AssetAnchor("polity", "DEU", share=1.0, is_dominant=True),
            AssetAnchor("priogrid", 123, share=1.0),
            AssetAnchor("h3", 456, resolution=6, share=1.0),
        ]

    def test_insert_writes_vertices_and_edges(self) -> None:
        client = FakeClient()
        counts = AssetWriter(client).save_batch([(_asset(), self._anchors())])

        self.assertEqual((counts.inserted, counts.updated, counts.skipped), (1, 0, 0))
        self.assertEqual(counts.anchors, 3)
        statements = [statement for statement, _ in client.calls]
        self.assertTrue(any("MERGE (a:SpatialAsset" in statement for statement in statements))
        self.assertTrue(any("MERGE (n:Polity" in statement for statement in statements))
        self.assertTrue(any("MERGE (n:Priogrid" in statement for statement in statements))
        self.assertTrue(any("MERGE (n:H3Cell" in statement for statement in statements))
        self.assertTrue(
            any("CREATE (a)-[r:located_in]->(p)" in statement for statement in statements)
        )

    def test_unchanged_asset_and_anchors_skip(self) -> None:
        client = FakeClient()
        writer = AssetWriter(client)
        writer.save_batch([(_asset(), self._anchors())])
        client.calls.clear()

        counts = writer.save_batch([(_asset(), self._anchors())])

        self.assertEqual(counts.skipped, 1)
        self.assertEqual(client.calls, [])

    def test_changed_asset_replaces_edges(self) -> None:
        client = FakeClient()
        writer = AssetWriter(client)
        writer.save_batch([(_asset(1), self._anchors())])
        client.calls.clear()

        counts = writer.save_batch([(_asset(2), self._anchors())])

        self.assertEqual(counts.updated, 1)
        statements = [statement for statement, _ in client.calls]
        self.assertTrue(any("DELETE r" in statement for statement in statements))

    def test_changed_anchors_update_without_content_change(self) -> None:
        client = FakeClient()
        writer = AssetWriter(client)
        writer.save_batch([(_asset(), self._anchors())])
        client.calls.clear()
        anchors = [*self._anchors(), AssetAnchor("polity", "AUT", share=0.01)]

        counts = writer.save_batch([(_asset(), anchors)])

        self.assertEqual(counts.updated, 1)
        self.assertTrue(any("DELETE r" in statement for statement, _ in client.calls))
