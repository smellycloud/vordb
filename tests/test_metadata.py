"""Tests for the metadata source download and table names."""

from __future__ import annotations

import io
import json
import unittest
import zipfile
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

from vordb.errors import ValidationError
from vordb.metadata.naturalearth import (
    ARCHIVE_NAME,
    SHAPEFILE_NAME,
    NaturalEarthSource,
    checksum,
)
from vordb.metadata.tables import (
    BUILDS,
    POLITIES,
    POLITY_PRIOGRID,
    build_table,
    polity_h3,
    qualified,
)


def _archive(member: str = SHAPEFILE_NAME, payload: bytes = b"shape") -> bytes:
    """Build a zip archive holding the given members."""
    return _members({member: payload})


def _members(entries: dict[str, bytes]) -> bytes:
    """Build a zip archive from a member mapping."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        for name, payload in entries.items():
            bundle.writestr(name, payload)
    return buffer.getvalue()


def _fetcher(payload: bytes) -> Callable[[str, Path], None]:
    """Return a fetcher that writes ``payload`` to the requested path."""

    def fetch(_url: str, path: Path) -> None:
        path.write_bytes(payload)

    return fetch


class DownloadTest(unittest.TestCase):
    directory: Path

    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name) / "naturalearth"

    def test_archive_is_written_and_unpacked(self) -> None:
        source = NaturalEarthSource()

        download = source.download(self.directory, fetch=_fetcher(_archive()))

        self.assertEqual(download.shapefile.read_bytes(), b"shape")
        self.assertEqual(download.version, "5.1.1")
        self.assertTrue((self.directory / ARCHIVE_NAME).is_file())

    def test_checksum_matches_the_archive(self) -> None:
        payload = _archive()

        download = NaturalEarthSource().download(self.directory, fetch=_fetcher(payload))

        self.assertEqual(download.checksum, checksum(self.directory / ARCHIVE_NAME))
        self.assertEqual(len(download.checksum), 64)

    def test_manifest_records_provenance(self) -> None:
        NaturalEarthSource().download(self.directory, fetch=_fetcher(_archive()))

        manifest = json.loads((self.directory / "provenance.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["version"], "5.1.1")
        self.assertEqual(manifest["shapefile"], SHAPEFILE_NAME)
        self.assertEqual(manifest["product"], "ne_10m_admin_0_countries")

    def test_missing_shapefile_is_reported(self) -> None:
        with self.assertRaises(ValidationError):
            NaturalEarthSource().download(self.directory, fetch=_fetcher(_archive("other.shp")))

    def test_escaping_member_is_refused(self) -> None:
        with self.assertRaises(ValidationError):
            NaturalEarthSource().download(self.directory, fetch=_fetcher(_archive("../evil.txt")))

    def test_repeat_download_is_stable(self) -> None:
        payload = _archive()
        source = NaturalEarthSource()

        first = source.download(self.directory, fetch=_fetcher(payload))
        second = source.download(self.directory, fetch=_fetcher(payload))

        self.assertEqual(first.checksum, second.checksum)

    def test_declared_version_matches_the_archive(self) -> None:
        entries = {SHAPEFILE_NAME: b"shape", "ne_10m_admin_0_countries.VERSION.txt": b"5.1.1\n"}

        download = NaturalEarthSource().download(self.directory, fetch=_fetcher(_members(entries)))

        self.assertEqual(download.version, "5.1.1")

    def test_version_mismatch_is_refused(self) -> None:
        entries = {SHAPEFILE_NAME: b"shape", "ne_10m_admin_0_countries.VERSION.txt": b"4.1.0\n"}

        with self.assertRaises(ValidationError):
            NaturalEarthSource().download(self.directory, fetch=_fetcher(_members(entries)))


class TableNameTest(unittest.TestCase):
    def test_namespace_is_metadata(self) -> None:
        self.assertTrue(POLITIES.startswith("metadata."))
        self.assertTrue(POLITY_PRIOGRID.startswith("metadata."))
        self.assertTrue(BUILDS.startswith("metadata."))

    def test_each_h3_resolution_has_its_own_table(self) -> None:
        names = [polity_h3(resolution) for resolution in range(7)]

        self.assertEqual(names[0], "metadata.polity_h3_r00")
        self.assertEqual(names[6], "metadata.polity_h3_r06")
        self.assertEqual(len(set(names)), 7)

    def test_out_of_range_resolution_is_rejected(self) -> None:
        for resolution in (-1, 7):
            with self.subTest(resolution=resolution), self.assertRaises(ValidationError):
                polity_h3(resolution)

    def test_build_table_is_a_sibling(self) -> None:
        self.assertEqual(build_table(POLITIES), "metadata.polities__build")

    def test_qualified_prefixes_the_catalog(self) -> None:
        self.assertEqual(qualified(POLITIES, "vordb"), "vordb.metadata.polities")

    def test_empty_catalog_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            qualified(POLITIES, "")

    def test_non_identifier_catalog_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            qualified(POLITIES, "vordb; DROP TABLE x")

    def test_non_identifier_table_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            qualified("metadata.polities`", "vordb")
