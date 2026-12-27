"""Tests for the metadata commands behind the CLI."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from tests.support import FakeSpark
from vordb.errors import ValidationError
from vordb.metadata import commands
from vordb.metadata.naturalearth import Download
from vordb.metadata.unm49 import COLUMNS
from vordb.metadata.upload import Uploader


class ResolutionTest(unittest.TestCase):
    def test_single_range_and_list_forms(self) -> None:
        self.assertEqual(commands.parse_resolutions("3"), [3])
        self.assertEqual(commands.parse_resolutions("0..3"), [0, 1, 2, 3])
        self.assertEqual(commands.parse_resolutions("5,1,1"), [1, 5])

    def test_invalid_forms_are_rejected(self) -> None:
        for value in ("", "7", "-1", "a", "0..9", "1,,2"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                commands.parse_resolutions(value)


class CommandTest(unittest.TestCase):
    directory: Path

    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def _manifest(self) -> Path:
        manifest = self.directory / "provenance.json"
        manifest.write_text(
            json.dumps(
                {
                    "version": "5.1.1",
                    "url": "https://example.test/ne.zip",
                    "sha256": "abc",
                    "shapefile": "ne_10m_admin_0_countries.shp",
                }
            ),
            encoding="utf-8",
        )
        return manifest

    def test_download_uses_the_default_target(self) -> None:
        with patch.object(commands, "NaturalEarthSource") as source:
            commands.download()

        source.return_value.download.assert_called_once_with(commands.DEFAULT_SOURCE_DIR)

    def test_download_m49_uses_the_default_target(self) -> None:
        with patch.object(commands, "download_un_m49") as download:
            commands.download_m49()

        download.assert_called_once_with(commands.DEFAULT_M49_DIR)

    def test_build_m49_reads_the_manifest(self) -> None:
        row = dict.fromkeys(COLUMNS, "x")
        with patch.object(commands, "load_un_m49") as load:
            load.return_value = MagicMock(rows=(row,))
            result = commands.build_m49(
                self.directory / "provenance.json", catalog="vordb", spark=FakeSpark()
            )

        self.assertEqual(result.table, "metadata.un_m49")
        load.assert_called_once_with(self.directory / "provenance.json")

    def test_upload_delegates_to_an_uploader(self) -> None:
        uploader = MagicMock(spec=Uploader)
        uploader.upload.return_value = "s3a://vordb/key"

        uris = commands.upload(self.directory / "a", "key", uploader=uploader)

        self.assertEqual(uris, ["s3a://vordb/key"])
        uploader.upload.assert_called_once()

    def test_build_polities_reads_the_manifest(self) -> None:
        spark = FakeSpark(count=5)

        results = commands.build_polities(self._manifest(), catalog="vordb", spark=spark)

        self.assertEqual(
            [result.table for result in results],
            ["metadata.polities", "metadata.polity_neighbours"],
        )
        self.assertTrue(all(result.rows == 5 for result in results))

    def test_build_priogrid_publishes_the_cell_table(self) -> None:
        result = commands.build_priogrid(catalog="vordb", spark=FakeSpark())

        self.assertEqual(result.table, "metadata.polity_priogrid")

    def test_build_h3_publishes_one_table_per_level(self) -> None:
        results = commands.build_h3([0, 1], catalog="vordb", spark=FakeSpark())

        self.assertEqual(
            [item.table for item in results],
            [
                "metadata.polity_h3_r00",
                "metadata.polity_h3_r01",
            ],
        )

    def test_manifest_without_fields_is_rejected(self) -> None:
        manifest = self.directory / "broken.json"
        manifest.write_text('{"version": "5.1.1"}', encoding="utf-8")

        with self.assertRaises(ValidationError):
            commands.build_polities(manifest, catalog="vordb", spark=FakeSpark())

    def test_missing_manifest_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            Download.load(self.directory / "absent.json")
