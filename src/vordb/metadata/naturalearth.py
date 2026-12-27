"""Natural Earth 1:10m admin-0 countries: download, verify and unpack.

The archive comes from Natural Earth's NACIS CDN, which serves the released
5.1.1 shapefile directly. The download streams through obstore with a progress
bar, records the archive's SHA-256 and extracts the shapefile beside a
``provenance.json`` manifest, so every later build can name the exact input it
used.
"""

from __future__ import annotations

import json
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TypeAlias

from vordb import storage
from vordb.errors import ValidationError
from vordb.hashing import file_sha256 as checksum

SOURCE_URL = "https://naciscdn.org/naturalearth/10m/cultural/ne_10m_admin_0_countries.zip"
"""Natural Earth 1:10m admin-0 countries archive."""

SOURCE_VERSION = "5.1.1"
"""Release the archive URL serves."""

ARCHIVE_NAME = "ne_10m_admin_0_countries.zip"
SHAPEFILE_NAME = "ne_10m_admin_0_countries.shp"
_VERSION_NAME = "ne_10m_admin_0_countries.VERSION.txt"

Fetcher: TypeAlias = Callable[[str, Path], None]
"""Writes the bytes at a URL to a path, injected by tests."""

__all__ = [
    "ARCHIVE_NAME",
    "SOURCE_URL",
    "SOURCE_VERSION",
    "Download",
    "NaturalEarthSource",
    "checksum",
]


@dataclass(frozen=True, slots=True)
class Download:
    """One verified download of the source archive."""

    directory: Path
    shapefile: Path
    checksum: str
    version: str
    url: str

    def to_manifest(self) -> dict[str, str]:
        """Return the provenance record written beside the archive."""
        return {
            "source": "naturalearth",
            "product": "ne_10m_admin_0_countries",
            "version": self.version,
            "url": self.url,
            "sha256": self.checksum,
            "shapefile": self.shapefile.name,
        }

    @classmethod
    def load(cls, manifest: Path) -> Download:
        """Rebuild the record from a ``provenance.json`` file.

        Raises:
            ValidationError: The manifest is unreadable or incomplete.
        """
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValidationError(f"Cannot read {manifest}: {exc}") from exc
        try:
            shapefile_name = str(data["shapefile"])
            version = str(data["version"])
            digest = str(data["sha256"])
            url = str(data["url"])
        except KeyError as exc:
            raise ValidationError(f"{manifest} is missing {exc.args[0]}") from exc
        directory = manifest.parent / Path(shapefile_name).stem
        return cls(
            directory=directory,
            shapefile=directory / shapefile_name,
            checksum=digest,
            version=version,
            url=url,
        )


@dataclass(frozen=True, slots=True)
class NaturalEarthSource:
    """The declared source: URL, release and archive name."""

    url: str = SOURCE_URL
    version: str = SOURCE_VERSION
    archive_name: str = ARCHIVE_NAME

    def download(self, target: Path, *, fetch: Fetcher | None = None) -> Download:
        """Fetch, hash, unpack and record the source under ``target``.

        Raises:
            ValidationError: The archive escapes ``target`` or lacks the shapefile.
        """
        target.mkdir(parents=True, exist_ok=True)
        archive = target / self.archive_name
        (fetch or _fetch)(self.url, archive)
        digest = checksum(archive)

        directory = target / Path(self.archive_name).stem
        _extract(archive, directory)
        shapefile = directory / SHAPEFILE_NAME
        if not shapefile.is_file():
            raise ValidationError(f"{archive} does not contain {SHAPEFILE_NAME}")
        _verify_version(directory, self.version)

        download = Download(
            directory=directory,
            shapefile=shapefile,
            checksum=digest,
            version=self.version,
            url=self.url,
        )
        manifest = target / "provenance.json"
        manifest.write_text(json.dumps(download.to_manifest(), indent=2) + "\n", encoding="utf-8")
        return download


def _fetch(url: str, path: Path) -> None:
    storage.download(url, path)


def _verify_version(directory: Path, expected: str) -> None:
    version_file = directory / _VERSION_NAME
    if not version_file.is_file():
        return
    actual = version_file.read_text(encoding="utf-8").strip()
    if actual != expected:
        raise ValidationError(f"{directory} holds Natural Earth {actual}, expected {expected}")


def _extract(archive: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    root = destination.resolve()
    with zipfile.ZipFile(archive) as bundle:
        for member in bundle.infolist():
            resolved = (destination / member.filename).resolve()
            if not resolved.is_relative_to(root):
                raise ValidationError(f"Archive member escapes {destination}: {member.filename}")
            bundle.extract(member, destination)
