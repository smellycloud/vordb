"""Tests for the UN M49 overview download and parser."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from vordb.errors import ValidationError
from vordb.metadata import unm49


def _row(index: int, *, code: str | None = None) -> list[str]:
    return [
        "001",
        "World",
        "002",
        "Africa",
        "015",
        "Northern Africa",
        "",
        "",
        f"Country {index}",
        code if code is not None else f"{index:03d}",
        "AA",
        f"A{index:02d}",
        "",
        "",
        "",
    ]


def _page(count: int = 200, *, duplicate: bool = False) -> str:
    header = "".join(
        f"<td>{column}</td>"
        for column in (
            "Global Code",
            "Global Name",
            "Region Code",
            "Region Name",
            "Sub-region Code",
            "Sub-region Name",
            "Intermediate Region Code",
            "Intermediate Region Name",
            "Country or Area",
            "M49 Code",
            "ISO-alpha2 Code",
            "ISO-alpha3 Code",
            "Least Developed Countries (LDC)",
            "Land Locked Developing Countries (LLDC)",
            "Small Island Developing States (SIDS)",
        )
    )
    rows = "".join(
        "<tr>"
        + "".join(f"<td>{cell}</td>" for cell in _row(index, code="001" if duplicate else None))
        + "</tr>"
        for index in range(1, count + 1)
    )
    return (
        '<table id = "downloadTableFR"><tr><td>ignored</td></tr></table>'
        f'<table id = "downloadTableEN"><thead><tr>{header}</tr></thead>'
        f"<tbody>{rows}</tbody></table>"
    )


class ParseTest(unittest.TestCase):
    def test_english_table_is_parsed(self) -> None:
        rows = unm49.parse(_page(200))

        self.assertEqual(len(rows), 200)
        self.assertEqual(rows[0]["country_name"], "Country 1")
        self.assertEqual(rows[0]["m49_code"], "001")
        self.assertEqual(rows[0]["iso_a3"], "A01")

    def test_short_table_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            unm49.parse(_page(3))

    def test_duplicate_codes_are_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            unm49.parse(_page(200, duplicate=True))

    def test_malformed_row_is_rejected(self) -> None:
        broken = _page(200).replace("<td>A01</td>", "<td>A01</td><td>extra</td>", 1)

        with self.assertRaises(ValidationError):
            unm49.parse(broken)


class DownloadTest(unittest.TestCase):
    directory: Path

    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name) / "un_m49"

    def _fetch(self, payload: str) -> unm49.Fetcher:
        def fetch(_url: str, path: Path) -> None:
            path.write_text(payload, encoding="utf-8")

        return fetch

    def test_page_and_rows_are_written(self) -> None:
        record = unm49.download(self.directory, fetch=self._fetch(_page()))

        self.assertEqual(len(record.rows), 200)
        self.assertEqual(record.checksum, unm49.checksum(self.directory / unm49.HTML_NAME))
        self.assertTrue((self.directory / unm49.ROWS_NAME).is_file())

    def test_manifest_round_trips(self) -> None:
        unm49.download(self.directory, fetch=self._fetch(_page()))

        manifest = json.loads((self.directory / "provenance.json").read_text(encoding="utf-8"))
        loaded = unm49.load(self.directory / "provenance.json")

        self.assertEqual(manifest["count"], "200")
        self.assertEqual(len(loaded.rows), 200)
        self.assertEqual(loaded.rows[0]["m49_code"], "001")

    def test_missing_manifest_is_reported(self) -> None:
        with self.assertRaises(ValidationError):
            unm49.load(self.directory / "absent.json")
