"""Tests for the metadata build statements and publication order."""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

from tests.support import FakeSpark
from vordb.errors import ValidationError
from vordb.metadata.build import MetadataBuilder, publish
from vordb.metadata.naturalearth import Download
from vordb.metadata.unm49 import COLUMNS
from vordb.space import Priogrid


def _creation(spark: FakeSpark) -> str:
    """Return the CREATE TABLE statement a build issued."""
    return next(statement for statement in spark.statements if statement.startswith("CREATE TABLE"))


def _download() -> Download:
    return Download(
        directory=Path("/data/naturalearth/ne_10m_admin_0_countries"),
        shapefile=Path("/data/naturalearth/ne_10m_admin_0_countries/ne_10m_admin_0_countries.shp"),
        checksum="abc123",
        version="5.1.1",
        url="https://example.test/ne.zip",
    )


class PolitiesBuildTest(unittest.TestCase):
    def test_shapefile_view_is_read_first(self) -> None:
        spark = FakeSpark()

        MetadataBuilder(spark).build_polities(_download())

        self.assertIn("USING shapefile", spark.statements[0])
        self.assertIn("ne_10m_admin_0_countries.shp", spark.statements[0])

    def test_polities_build_returns_both_tables(self) -> None:
        spark = FakeSpark()

        results = MetadataBuilder(spark).build_polities(_download())

        self.assertEqual(
            [result.table for result in results],
            ["metadata.polities", "metadata.polity_neighbours"],
        )

    def test_neighbour_table_derives_shared_borders(self) -> None:
        spark = FakeSpark()

        MetadataBuilder(spark).build_polities(_download())

        created = [
            statement for statement in spark.statements if statement.startswith("CREATE TABLE")
        ]
        neighbours = next(
            statement for statement in created if "polity_neighbours__build" in statement
        )
        self.assertIn("metadata.polities__build", neighbours)
        self.assertIn("ST_MakeValid", neighbours)
        self.assertIn("ST_Intersects", neighbours)
        self.assertIn("ST_Boundary", neighbours)
        self.assertIn("ST_LengthSpheroid", neighbours)
        self.assertIn("shared_border_km", neighbours)
        self.assertIn("WHERE shared_border_m > 0", neighbours)
        self.assertIn("'5.1.1' AS source_version", neighbours)

    def test_table_carries_geometry_area_and_provenance(self) -> None:
        spark = FakeSpark()

        MetadataBuilder(spark).build_polities(_download())

        create = _creation(spark)
        self.assertIn("metadata.polities__build", create)
        self.assertIn("ST_MakeValid(geometry) AS valid_geometry", create)
        self.assertIn("ST_AsBinary(valid_geometry) AS geometry_wkb", create)
        self.assertIn("ST_AreaSpheroid", create)
        self.assertIn("'5.1.1' AS source_version", create)
        self.assertIn("'abc123' AS source_checksum", create)
        self.assertIn(r"trim(regexp_replace(ADM0_A3, '\\p{Cntrl}', '')) AS adm0_a3", create)
        self.assertIn("AS iso_a3_eh", create)
        self.assertIn("AS un_a3", create)


class UnM49BuildTest(unittest.TestCase):
    def test_rows_are_written_in_batches(self) -> None:
        spark = FakeSpark()
        rows = [dict.fromkeys(COLUMNS, f"value-{index}") for index in range(3)]

        result = MetadataBuilder(spark).build_un_m49(rows)

        staged = "\n".join(spark.statements)
        self.assertEqual(result.table, "metadata.un_m49")
        self.assertIn("CREATE TABLE vordb.metadata.un_m49__build", staged)
        self.assertIn("global_code STRING", staged)
        self.assertIn("INSERT INTO vordb.metadata.un_m49__build", staged)

    def test_empty_rows_are_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            MetadataBuilder(FakeSpark()).build_un_m49([])


class PriogridBuildTest(unittest.TestCase):
    def test_cells_are_generated_arithmetically(self) -> None:
        spark = FakeSpark()

        MetadataBuilder(spark).build_priogrid()

        create = _creation(spark)
        self.assertIn(f"range(1, {Priogrid.cell_count + 1})", create)
        self.assertIn("ST_PolygonFromEnvelope", create)
        self.assertIn("% 720", create)

    def test_shares_use_the_equal_area_crs(self) -> None:
        spark = FakeSpark()

        MetadataBuilder(spark).build_priogrid()

        create = _creation(spark)
        self.assertIn("ST_Intersection", create)
        self.assertIn("ST_Intersects", create)
        self.assertIn("ST_AreaSpheroid", create)
        self.assertIn("ST_GeomToGeography", create)
        self.assertIn("ST_GeogToGeometry", create)
        self.assertIn("LEAST(overlap_m2, cell_m2)", create)
        self.assertIn("p.adm0_a3", create)
        self.assertIn("LEFT JOIN ranked r ON c.gid = r.gid", create)


class H3BuildTest(unittest.TestCase):
    def test_resolution_selects_the_table_and_the_sedona_function(self) -> None:
        spark = FakeSpark()

        result = MetadataBuilder(spark).build_h3(3)

        create = _creation(spark)
        self.assertEqual(result.table, "metadata.polity_h3_r03")
        self.assertIn("metadata.polity_h3_r03__build", create)
        self.assertIn("metadata.h3_cells_r03", create)
        self.assertIn("3 AS resolution", create)
        self.assertIn("ST_AreaSpheroid", create)
        self.assertIn("COALESCE(r.position = 1, false) AS is_dominant", create)
        self.assertIn("ST_IsValid", create)
        self.assertIn("ST_Intersects(p.geography, v.geography)", create)
        self.assertIn("v.wrapped", create)

    def test_overlap_is_computed_up_to_the_limit(self) -> None:
        spark = FakeSpark()

        MetadataBuilder(spark).build_h3(4)

        create = _creation(spark)
        self.assertIn("ST_AreaSpheroid", create)
        self.assertIn("ST_GeomToGeography", create)
        self.assertIn("ST_GeogToGeometry", create)
        self.assertIn("LEAST(overlap_m2, cell_m2)", create)
        self.assertIn("LEAST(overlap_m2 / cell_m2, 1.0)", create)

    def test_coarse_resolution_aggregates_r03_children(self) -> None:
        spark = FakeSpark()

        result = MetadataBuilder(spark).build_h3(1)

        create = _creation(spark)
        self.assertEqual(result.table, "metadata.polity_h3_r01")
        self.assertIn("metadata.polity_h3_r03", create)
        self.assertIn("h3_parent_map", create)
        self.assertIn("SUM(b.overlap_area_km2)", create)
        self.assertIn("PARTITION BY h3_index ORDER BY share DESC", create)

    def test_membership_override_skips_overlap(self) -> None:
        spark = FakeSpark()

        with patch("vordb.metadata.build._antarctica_batches", return_value=iter(())):
            MetadataBuilder(spark).build_h3(5, overlap=False)

        staged = "\n".join(spark.statements)
        self.assertIn("ST_H3CellIDs(p.geometry, 5, false)", staged)
        self.assertIn("metadata.h3_assign_r05", staged)
        self.assertIn("CAST(NULL AS DOUBLE) AS share", staged)

    def test_overlap_is_computed_above_the_single_query_limit(self) -> None:
        spark = FakeSpark()

        with patch("vordb.metadata.build._antarctica_batches", return_value=iter(())):
            MetadataBuilder(spark).build_h3(5)

        staged = "\n".join(spark.statements)
        self.assertIn("INSERT INTO vordb.metadata.polity_h3_r05__build", staged)
        self.assertIn("metadata.h3_assign_r05", staged)
        self.assertIn("ST_AreaSpheroid", staged)
        self.assertIn("ST_GeomToGeography", staged)
        self.assertIn("ST_GeogToGeometry", staged)
        self.assertIn("p.adm0_a3 = v.adm0_a3", staged)
        self.assertIn("LEAST(overlap_m2, cell_m2)", staged)
        self.assertIn(
            "CASE WHEN cell_m2 > 0 THEN LEAST(overlap_m2 / cell_m2, 1.0) ELSE 0.0 END AS share",
            staged,
        )

    def test_high_resolution_overlap_is_bucketed(self) -> None:
        spark = FakeSpark(count=1_200_000)

        with patch("vordb.metadata.build._antarctica_batches", return_value=iter(())):
            MetadataBuilder(spark).build_h3(6)

        inserts = [
            statement
            for statement in spark.statements
            if statement.startswith("INSERT INTO vordb.metadata.polity_h3_r06__build")
        ]
        self.assertEqual(len(inserts), 4)
        self.assertTrue(
            any("pmod(xxhash64(h3_index), 3) = 0" in statement for statement in inserts)
        )
        self.assertTrue(
            any("pmod(xxhash64(h3_index), 3) = 2" in statement for statement in inserts)
        )

    def test_out_of_range_resolution_is_rejected_before_any_statement(self) -> None:
        spark = FakeSpark()

        with self.assertRaises(ValidationError):
            MetadataBuilder(spark).build_h3(7)

        self.assertEqual(spark.statements, [])


class PublicationTest(unittest.TestCase):
    def test_drop_precedes_rename(self) -> None:
        spark = FakeSpark()

        publish(spark, "vordb", "metadata.polities")

        self.assertEqual(
            spark.statements,
            [
                "DROP TABLE IF EXISTS vordb.metadata.polities",
                "ALTER TABLE vordb.metadata.polities__build RENAME TO metadata.polities",
            ],
        )

    def test_empty_staging_table_is_not_published(self) -> None:
        spark = FakeSpark(count=0)

        with self.assertRaises(ValidationError):
            MetadataBuilder(spark).build_priogrid()

        self.assertNotIn("DROP TABLE IF EXISTS vordb.metadata.polity_priogrid", spark.statements)

    def test_build_is_recorded_after_publication(self) -> None:
        spark = FakeSpark()

        result = MetadataBuilder(spark).build_h3(2)

        rename = next(i for i, s in enumerate(spark.statements) if s.startswith("ALTER TABLE"))
        insert = next(i for i, s in enumerate(spark.statements) if s.startswith("INSERT INTO"))
        self.assertLess(rename, insert)
        self.assertIn("metadata.polity_h3_r02", spark.statements[rename])
        self.assertEqual(result.rows, 10)

    def test_empty_catalog_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            MetadataBuilder(FakeSpark(), catalog="")
