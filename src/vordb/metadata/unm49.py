"""UN M49 country and area codes: download the overview page and parse its table.

The UN Statistics Division publishes M49 as a server-rendered HTML table, not a
CSV or JSON file. The download keeps that page byte-for-byte, records its
SHA-256, and parses the English table into rows for ``metadata.un_m49``.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import TypeAlias

from vordb import storage
from vordb.errors import ValidationError
from vordb.hashing import file_sha256 as checksum

SOURCE_URL = "https://unstats.un.org/unsd/methodology/m49/overview/"
"""UN M49 overview page."""

TABLE_ID = "downloadTableEN"
"""Identifier of the English table on the overview page."""

HTML_NAME = "m49_overview.html"
ROWS_NAME = "un_m49.json"

COLUMNS: tuple[str, ...] = (
    "global_code",
    "global_name",
    "region_code",
    "region_name",
    "subregion_code",
    "subregion_name",
    "intermediate_region_code",
    "intermediate_region_name",
    "country_name",
    "m49_code",
    "iso_a2",
    "iso_a3",
    "ldc",
    "lldc",
    "sids",
)
"""Column order of the English overview table."""

_MIN_ROWS = 200
_MAX_ROWS = 400

Fetcher: TypeAlias = Callable[[str, Path], None]
"""Writes the bytes at a URL to a path, injected by tests."""

__all__ = [
    "COLUMNS",
    "HTML_NAME",
    "ROWS_NAME",
    "SOURCE_URL",
    "UnM49Download",
    "checksum",
    "download",
    "load",
    "parse",
]


@dataclass(frozen=True, slots=True)
class UnM49Download:
    """One verified download of the UN M49 overview page."""

    directory: Path
    html: Path
    checksum: str
    url: str
    rows: tuple[dict[str, str], ...]

    def to_manifest(self) -> dict[str, str]:
        """Return the provenance record written beside the page."""
        return {
            "source": "un_m49",
            "product": "m49_overview",
            "url": self.url,
            "sha256": self.checksum,
            "html": self.html.name,
            "rows": self.rows_file.name,
            "count": str(len(self.rows)),
        }

    @property
    def rows_file(self) -> Path:
        """Return the parsed rows written beside the page."""
        return self.directory / ROWS_NAME


def download(target: Path, *, fetch: Fetcher | None = None) -> UnM49Download:
    """Fetch, hash and parse the M49 overview under ``target``.

    Raises:
        ValidationError: The page holds no usable table.
    """
    target.mkdir(parents=True, exist_ok=True)
    html = target / HTML_NAME
    (fetch or _fetch)(SOURCE_URL, html)
    rows = parse(html.read_text(encoding="utf-8"))
    download_record = UnM49Download(
        directory=target,
        html=html,
        checksum=checksum(html),
        url=SOURCE_URL,
        rows=tuple(rows),
    )
    download_record.rows_file.write_text(
        json.dumps(rows, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    manifest = target / "provenance.json"
    manifest.write_text(
        json.dumps(download_record.to_manifest(), indent=2) + "\n",
        encoding="utf-8",
    )
    return download_record


def load(manifest: Path) -> UnM49Download:
    """Rebuild the record from a ``provenance.json`` file.

    Raises:
        ValidationError: The manifest or parsed rows are unreadable.
    """
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValidationError(f"Cannot read {manifest}: {exc}") from exc
    directory = manifest.parent
    try:
        html = directory / str(data["html"])
        digest = str(data["sha256"])
        url = str(data["url"])
        rows_path = directory / str(data["rows"])
        rows = json.loads(rows_path.read_text(encoding="utf-8"))
    except (KeyError, OSError, json.JSONDecodeError) as exc:
        raise ValidationError(f"{manifest} is incomplete: {exc}") from exc
    if not isinstance(rows, list):
        raise ValidationError(f"{rows_path} does not hold a row list")
    return UnM49Download(
        directory=directory,
        html=html,
        checksum=digest,
        url=url,
        rows=tuple(dict(row) for row in rows),
    )


def parse(payload: str) -> list[dict[str, str]]:
    """Parse the English M49 table into one mapping per country or area.

    Raises:
        ValidationError: The table is missing, short, or has duplicate codes.
    """
    parser = _TableParser(TABLE_ID)
    parser.feed(payload)
    parser.close()
    rows = parser.rows
    if rows and rows[0] and rows[0][0].lower() == "global code":
        rows = rows[1:]
    parsed: list[dict[str, str]] = []
    for row in rows:
        if len(row) != len(COLUMNS):
            raise ValidationError(f"M49 row has {len(row)} cells, expected {len(COLUMNS)}")
        parsed.append(dict(zip(COLUMNS, row, strict=True)))
    if not _MIN_ROWS <= len(parsed) <= _MAX_ROWS:
        raise ValidationError(f"M49 table has {len(parsed)} rows, expected 200-400")
    codes = [row["m49_code"] for row in parsed]
    if any(not code for code in codes):
        raise ValidationError("M49 table holds a row without an M49 code")
    if len(set(codes)) != len(codes):
        raise ValidationError("M49 table holds duplicate M49 codes")
    return parsed


def _fetch(url: str, path: Path) -> None:
    storage.download(url, path)


class _TableParser(HTMLParser):
    """Collect the rows of one table identified by ``id``."""

    def __init__(self, table_id: str) -> None:
        """Bind the table identifier and start with no rows."""
        super().__init__(convert_charrefs=True)
        self._table_id = table_id
        self._in_table = False
        self._in_row = False
        self._in_cell = False
        self._cell: list[str] = []
        self._row: list[str] = []
        self.rows: list[list[str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Open the target table, a row, or a cell."""
        if tag == "table":
            self._in_table = dict(attrs).get("id") == self._table_id
        elif self._in_table and tag == "tr":
            self._in_row = True
            self._row = []
        elif self._in_table and self._in_row and tag in {"td", "th"}:
            self._in_cell = True
            self._cell = []

    def handle_endtag(self, tag: str) -> None:
        """Close a cell, row or the target table."""
        if tag == "table":
            self._in_table = False
        elif self._in_table and tag in {"td", "th"} and self._in_cell:
            self._row.append(" ".join("".join(self._cell).split()))
            self._in_cell = False
        elif self._in_table and tag == "tr" and self._in_row:
            if self._row:
                self.rows.append(self._row)
            self._in_row = False

    def handle_data(self, data: str) -> None:
        """Keep the text of the current cell."""
        if self._in_cell:
            self._cell.append(data)
