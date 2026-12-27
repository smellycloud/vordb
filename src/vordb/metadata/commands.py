"""Operations behind ``vordb metadata``.

Each function is one command: download the source, upload it to the bucket Spark
reads, or build one metadata table through Spark Connect.
"""

from __future__ import annotations

import importlib
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast

from vordb.config import HOME_DIR, Settings
from vordb.errors import ValidationError
from vordb.metadata.build import (
    DERIVED_BASE_RESOLUTION,
    BuildResult,
    MetadataBuilder,
    SparkLike,
)
from vordb.metadata.naturalearth import Download, NaturalEarthSource
from vordb.metadata.unm49 import UnM49Download
from vordb.metadata.unm49 import download as download_un_m49
from vordb.metadata.unm49 import load as load_un_m49
from vordb.metadata.upload import Uploader
from vordb.space import H3_MAX_RESOLUTION

DEFAULT_SOURCE_DIR = HOME_DIR / "naturalearth"
"""Where ``vordb metadata download`` unpacks the source."""

DEFAULT_M49_DIR = HOME_DIR / "un_m49"
"""Where ``vordb metadata download-m49`` stores the overview page."""

_SEDONA_JOIN_CONF = "spark.sedona.join.autoBroadcastJoinThreshold"
"""Pins Sedona to the shuffled range join; the broadcast index fails on Spark 4.1."""

__all__ = [
    "DEFAULT_M49_DIR",
    "DEFAULT_SOURCE_DIR",
    "build_h3",
    "build_m49",
    "build_polities",
    "build_priogrid",
    "download",
    "download_m49",
    "parse_resolutions",
    "spark_session",
    "upload",
]


def download(target: Path | None = None) -> Download:
    """Fetch and verify the Natural Earth source."""
    return NaturalEarthSource().download(target or DEFAULT_SOURCE_DIR)


def download_m49(target: Path | None = None) -> UnM49Download:
    """Fetch and parse the UN M49 overview page."""
    return download_un_m49(target or DEFAULT_M49_DIR)


def upload(path: Path, key: str, uploader: Uploader | None = None) -> list[str]:
    """Copy a file, or every file under a directory, into the configured bucket."""
    target = uploader or Uploader.from_settings()
    if path.is_dir():
        return target.upload_tree(path, key)
    return [target.upload(path, key)]


def spark_session(url: str | None = None) -> SparkLike:
    """Open the configured Spark Connect session.

    Raises:
        ValidationError: ``pyspark`` is not installed.
    """
    settings = Settings.load()
    try:
        module = importlib.import_module("pyspark.sql")
    except ImportError as exc:
        raise ValidationError("pyspark is not installed; install vordb[spark]") from exc
    builder: Any = module.SparkSession.builder
    session = builder.remote(url or settings.spark_connect).config(_SEDONA_JOIN_CONF, "-1")
    return cast("SparkLike", session.getOrCreate())


def build_polities(
    manifest: Path,
    *,
    source: str | None = None,
    catalog: str | None = None,
    spark: SparkLike | None = None,
) -> list[BuildResult]:
    """Publish ``metadata.polities`` from a downloaded source."""
    builder = MetadataBuilder(spark or spark_session(), catalog=_catalog(catalog))
    return builder.build_polities(Download.load(manifest), source=source)


def build_priogrid(
    *,
    catalog: str | None = None,
    spark: SparkLike | None = None,
) -> BuildResult:
    """Publish ``metadata.polity_priogrid``."""
    return MetadataBuilder(spark or spark_session(), catalog=_catalog(catalog)).build_priogrid()


def build_m49(
    manifest: Path | None = None,
    *,
    catalog: str | None = None,
    spark: SparkLike | None = None,
) -> BuildResult:
    """Publish ``metadata.un_m49`` from a downloaded overview."""
    record = load_un_m49(manifest or DEFAULT_M49_DIR / "provenance.json")
    builder = MetadataBuilder(spark or spark_session(), catalog=_catalog(catalog))
    return builder.build_un_m49(record.rows)


def build_h3(
    resolutions: Sequence[int],
    *,
    catalog: str | None = None,
    spark: SparkLike | None = None,
) -> list[BuildResult]:
    """Publish one ``metadata.polity_h3_rXX`` table per resolution.

    Resolutions 0-2 aggregate the r03 overlap rows, so r03 is built first as a
    dependency when requested levels include any coarse level.
    """
    builder = MetadataBuilder(spark or spark_session(), catalog=_catalog(catalog))
    requested = list(resolutions)
    levels = set(requested)
    if any(level < DERIVED_BASE_RESOLUTION for level in requested):
        levels.add(DERIVED_BASE_RESOLUTION)
    ordered = sorted(levels, key=lambda level: (level != DERIVED_BASE_RESOLUTION, level))
    results: dict[int, BuildResult] = {}
    for resolution in ordered:
        builder.build_h3_domain(resolution)
        results[resolution] = builder.build_h3(resolution)
    return [results[level] for level in requested]


def parse_resolutions(value: str) -> list[int]:
    """Parse ``3``, ``0..6`` or ``0,2,6`` into ascending unique resolutions.

    Raises:
        ValidationError: A part is not an integer or is outside 0-6.
    """
    found: list[int] = []
    for part in value.split(","):
        text = part.strip()
        if not text:
            raise ValidationError(f"Empty resolution in {value!r}")
        if ".." in text:
            low, _, high = text.partition("..")
            found.extend(range(_level(low), _level(high) + 1))
        else:
            found.append(_level(text))
    return sorted(set(found))


def _level(text: str) -> int:
    try:
        level = int(text)
    except ValueError as exc:
        raise ValidationError(f"Not a resolution: {text!r}") from exc
    if not 0 <= level <= H3_MAX_RESOLUTION:
        raise ValidationError(f"Resolution must be 0-{H3_MAX_RESOLUTION}, got {level}")
    return level


def _catalog(catalog: str | None) -> str:
    return catalog or Settings.load().catalog
