# ruff: noqa: S608 - this module generates DDL; identifiers are validated by
# vordb.metadata.tables.qualified and every value is a bound literal.
"""Build the ``metadata`` Iceberg tables from the Natural Earth source.

Every build writes a ``__build`` staging table, checks it holds rows, then drops
the published table and renames staging into place. RustFS rejects staged
replacement, so the rename is the only publication step that keeps a half-written
table from being read.

Priogrid cells are generated arithmetically and assigned by clipped area share,
with ``ST_AreaSpheroid`` for the geodesic WGS84 area in square metres. Overlaps
are intersected as Geography and converted back to Geometry before measuring:
a planar intersection joins antimeridian vertices the long way round and
misreads a polar cell as its complement. H3 cells are assigned by centroid fill
(``ST_H3CellIDs(..., false)``). Antarctica is excluded from the H3 fill:
its ring encloses the pole, and H3 polyfill refuses it.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from typing import Any, Final, Protocol
from uuid import uuid4

import h3
import shapely
from shapely.geometry import Polygon

from vordb.errors import ValidationError
from vordb.metadata.naturalearth import Download
from vordb.metadata.tables import (
    BUILDS,
    POLITIES,
    POLITY_NEIGHBOURS,
    POLITY_PRIOGRID,
    UN_M49,
    build_table,
    h3_cells,
    polity_h3,
    qualified,
)
from vordb.metadata.unm49 import COLUMNS as M49_COLUMNS
from vordb.space import Priogrid

_SOURCE_COLUMNS: Final[tuple[str, ...]] = (
    "ADM0_A3",
    "NAME",
    "NAME_LONG",
    "FORMAL_EN",
    "SOVEREIGNT",
    "TYPE",
    "ISO_A2",
    "ISO_A2_EH",
    "ISO_A3",
    "ISO_A3_EH",
    "ISO_N3",
    "ISO_N3_EH",
    "UN_A3",
    "WB_A2",
    "WB_A3",
    "CONTINENT",
    "REGION_UN",
    "SUBREGION",
    "REGION_WB",
)
_SOURCE_VIEW: Final = "ne_admin0_src"

_OVERLAP_SINGLE_QUERY_MAX: Final = 4
"""Largest H3 resolution whose full-domain overlap fits one Spark query."""

_OVERLAP_CHUNK_ROWS: Final = 500_000
"""Assigned cells per bucketed overlap insert above the single-query limit."""

DERIVED_BASE_RESOLUTION: Final = 3
"""Finest source resolution for coarse tables; 0-2 aggregate its overlaps."""

__all__ = ["DERIVED_BASE_RESOLUTION", "BuildResult", "MetadataBuilder", "publish"]


class SparkLike(Protocol):
    """The slice of ``SparkSession`` these builds use."""

    def sql(self, statement: str) -> Any:
        """Run one statement and return a DataFrame."""

    def createDataFrame(self, rows: Any, schema: Any) -> Any:
        """Build a DataFrame from local rows."""


@dataclass(frozen=True, slots=True)
class BuildResult:
    """Outcome of one published build."""

    table: str
    rows: int
    run_id: str


class MetadataBuilder:
    """Write the polity and polity-to-cell tables through Spark."""

    def __init__(self, spark: SparkLike, *, catalog: str = "vordb") -> None:
        """Bind the session and the Iceberg catalog name."""
        if not catalog:
            raise ValidationError("catalog must not be empty")
        self._spark = spark
        self._catalog = catalog

    def build_polities(self, download: Download, *, source: str | None = None) -> list[BuildResult]:
        """Publish ``metadata.polities`` and ``metadata.polity_neighbours``.

        ``source`` overrides the shapefile location with the path the Spark
        server resolves, such as an ``s3a://`` URI. The local path only works
        when Spark runs in the same filesystem namespace as this process.
        """
        self._spark.sql(_source_view(download, source))
        self._spark.sql(f"DROP TABLE IF EXISTS {qualified(build_table(POLITIES), self._catalog)}")
        self._spark.sql(_polities_create(download, self._catalog))
        self._spark.sql(
            f"DROP TABLE IF EXISTS {qualified(build_table(POLITY_NEIGHBOURS), self._catalog)}"
        )
        self._spark.sql(_polity_neighbours_create(download, self._catalog))
        return [
            self._publish(POLITIES, "polities", None),
            self._publish(POLITY_NEIGHBOURS, "polity_neighbours", None),
        ]

    def build_priogrid(self) -> BuildResult:
        """Publish ``metadata.polity_priogrid``."""
        self._spark.sql(
            f"DROP TABLE IF EXISTS {qualified(build_table(POLITY_PRIOGRID), self._catalog)}"
        )
        self._spark.sql(_priogrid_create(self._catalog))
        return self._publish(POLITY_PRIOGRID, "polity_priogrid", None)

    def build_un_m49(self, rows: Sequence[Mapping[str, str]]) -> BuildResult:
        """Publish ``metadata.un_m49`` from parsed overview rows.

        Raises:
            ValidationError: No rows were parsed.
        """
        if not rows:
            raise ValidationError("un_m49 rows are empty; nothing to build")
        staging = qualified(build_table(UN_M49), self._catalog)
        self._spark.sql(f"DROP TABLE IF EXISTS {staging}")
        self._spark.sql(_un_m49_create(staging))
        for batch in _row_batches(rows):
            frame = self._spark.createDataFrame(batch, list(M49_COLUMNS))
            frame.createOrReplaceTempView("un_m49_batch")
            self._spark.sql(
                f"INSERT INTO {staging} SELECT {', '.join(M49_COLUMNS)} FROM un_m49_batch"
            )
        return self._publish(UN_M49, "un_m49", None)

    def build_h3(self, resolution: int, *, overlap: bool | None = None) -> BuildResult:
        """Publish ``metadata.polity_h3_rXX`` for one resolution.

        ``overlap`` selects the per-cell area share and defaults to true. r03
        and r04 run as one Spark query; r05 and r06 stage the calculation in
        bounded buckets over the centroid-assigned cells. r00-r02 aggregate
        the r03 overlap rows through the H3 parent map because Sedona 1.9.1 S2
        ``ST_Intersection`` can fail on a coarse H3 cell; the child-cell areas
        sum to the parent within 1e-5. Passing false requests the
        membership-only table.
        """
        table = polity_h3(resolution)
        use_overlap = True if overlap is None else overlap
        if not use_overlap:
            return self._build_membership(resolution)
        self._spark.sql(f"DROP TABLE IF EXISTS {qualified(build_table(table), self._catalog)}")
        if resolution < DERIVED_BASE_RESOLUTION:
            self._build_h3_coarse(resolution)
        elif resolution <= _OVERLAP_SINGLE_QUERY_MAX:
            self._spark.sql(_h3_create(self._catalog, resolution))
        else:
            self._build_h3_overlap_staged(resolution)
        return self._publish(table, "polity_h3", resolution)

    def build_h3_domain(self, resolution: int) -> BuildResult:
        """Publish the full H3 cell domain ``metadata.h3_cells_rXX``.

        Every cell at the resolution is written, assigned or not, so the polity
        table can keep the unassigned ones.
        """
        table = h3_cells(resolution)
        staging = qualified(build_table(table), self._catalog)
        self._spark.sql(f"DROP TABLE IF EXISTS {staging}")
        self._spark.sql(f"CREATE TABLE {staging} (h3_index LONG, resolution INT) USING iceberg")
        for batch in _domain_batches(resolution):
            frame = self._spark.createDataFrame(batch, ["h3_index", "resolution"])
            frame.createOrReplaceTempView("h3_domain_batch")
            self._spark.sql(
                f"INSERT INTO {staging} SELECT h3_index, resolution FROM h3_domain_batch"
            )
        return self._publish(table, "h3_cells", resolution)

    def _build_h3_coarse(self, resolution: int) -> None:
        """Stage a coarse table by summing r03 child overlaps per parent."""
        table = polity_h3(resolution)
        staging = qualified(build_table(table), self._catalog)
        base = qualified(polity_h3(DERIVED_BASE_RESOLUTION), self._catalog)
        self._spark.createDataFrame(
            _parent_map_rows(resolution),
            "h3_index LONG, parent_index LONG",
        ).createOrReplaceTempView("h3_parent_map")
        self._spark.sql(_h3_coarse_create(self._catalog, resolution, staging, base))

    def _build_membership(self, resolution: int) -> BuildResult:
        """Build a membership-only polity table in stages.

        The Spark fill covers every polity except Antarctica; the polar ring is
        filled in Python, because a tiled Spark union of millions of cells
        exhausts the driver heap.
        """
        table = polity_h3(resolution)
        staging = qualified(build_table(table), self._catalog)
        assignment = qualified(f"metadata.h3_assign_r{resolution:02d}", self._catalog)
        self._stage_assignment(resolution, assignment)
        self._spark.sql(f"DROP TABLE IF EXISTS {staging}")
        self._spark.sql(_membership_join(self._catalog, resolution, staging, assignment))
        result = self._publish(table, "polity_h3", resolution)
        self._spark.sql(f"DROP TABLE IF EXISTS {assignment}")
        return result

    def _build_h3_overlap_staged(self, resolution: int) -> None:
        """Stage exact overlap shares for every assigned cell at one level.

        The centroid assignment bounds the geometry join to land cells and
        carries the dominant polity. Each cell is intersected with that one
        polity in bounded buckets, then the unassigned domain rows are written
        with null shares.
        """
        table = polity_h3(resolution)
        staging = qualified(build_table(table), self._catalog)
        assignment = qualified(f"metadata.h3_assign_r{resolution:02d}", self._catalog)
        self._stage_assignment(resolution, assignment)
        self._spark.sql(_h3_staging_create(staging))
        buckets = _bucket_count(self._spark, assignment)
        for bucket in range(buckets):
            self._spark.sql(
                _h3_overlap_insert(
                    self._catalog, resolution, staging, assignment, (bucket, buckets)
                )
            )
        self._spark.sql(_h3_unassigned_insert(self._catalog, resolution, staging))
        self._spark.sql(f"DROP TABLE IF EXISTS {assignment}")

    def _stage_assignment(self, resolution: int, assignment: str) -> None:
        """Create the centroid assignment table and add the Antarctic cells."""
        self._spark.sql(f"DROP TABLE IF EXISTS {assignment}")
        self._spark.sql(_assignment_create(self._catalog, resolution, assignment))
        for batch in _antarctica_batches(self._spark, self._catalog, resolution):
            frame = self._spark.createDataFrame(batch, ["h3_index", "adm0_a3", "is_dominant"])
            frame.createOrReplaceTempView("ata_batch")
            self._spark.sql(
                f"INSERT INTO {assignment} SELECT h3_index, adm0_a3, is_dominant FROM ata_batch"
            )

    def _publish(self, table: str, kind: str, resolution: int | None) -> BuildResult:
        staging = build_table(table)
        rows = self._count(staging)
        if rows < 1:
            raise ValidationError(f"{staging} is empty; nothing was published")
        publish(self._spark, self._catalog, table)
        run_id = uuid4().hex
        self._record(kind, resolution, rows, run_id)
        return BuildResult(table=table, rows=rows, run_id=run_id)

    def _count(self, table: str) -> int:
        rows = self._spark.sql(f"SELECT count(*) AS rows FROM {qualified(table, self._catalog)}")
        return int(rows.collect()[0][0])

    def _record(self, kind: str, resolution: int | None, rows: int, run_id: str) -> None:
        self._spark.sql(_builds_create(self._catalog))
        level = "CAST(NULL AS INT)" if resolution is None else str(resolution)
        self._spark.sql(
            f"INSERT INTO {qualified(BUILDS, self._catalog)} "
            f"SELECT {_literal(kind)}, {level}, {_literal(run_id)}, {rows}, current_timestamp()"
        )


def publish(spark: SparkLike, catalog: str, table: str) -> None:
    """Drop the published table and rename the staging table into its place.

    The destination stays unqualified: the REST catalog behind Spark Connect reads
    a catalog-qualified destination as part of the namespace and refuses it.
    """
    spark.sql(f"DROP TABLE IF EXISTS {qualified(table, catalog)}")
    spark.sql(f"ALTER TABLE {qualified(build_table(table), catalog)} RENAME TO {table}")


def _source_view(download: Download, source: str | None) -> str:
    location = source or str(download.shapefile)
    return (
        f"CREATE OR REPLACE TEMPORARY VIEW {_SOURCE_VIEW} USING shapefile "
        f"OPTIONS (path {_literal(location)})"
    )


def _polities_create(download: Download, catalog: str) -> str:
    columns = ",\n  ".join(f"{_clean(name)} AS {name.lower()}" for name in _SOURCE_COLUMNS)
    return (
        f"CREATE TABLE {qualified(build_table(POLITIES), catalog)} USING iceberg AS\n"
        f"WITH source AS (\n"
        f"  SELECT *, ST_MakeValid(geometry) AS valid_geometry FROM {_SOURCE_VIEW}\n"
        f"  WHERE ADM0_A3 IS NOT NULL AND ADM0_A3 <> ''\n"
        f")\n"
        f"SELECT\n  {columns},\n"
        f"  ST_AsBinary(valid_geometry) AS geometry_wkb,\n"
        f"  ST_XMin(ST_Envelope(valid_geometry)) AS bbox_min_lon,\n"
        f"  ST_YMin(ST_Envelope(valid_geometry)) AS bbox_min_lat,\n"
        f"  ST_XMax(ST_Envelope(valid_geometry)) AS bbox_max_lon,\n"
        f"  ST_YMax(ST_Envelope(valid_geometry)) AS bbox_max_lat,\n"
        f"  {_area_m2('valid_geometry')} / 1000000.0 AS area_km2,\n"
        f"  {_literal(download.version)} AS source_version,\n"
        f"  {_literal(download.checksum)} AS source_checksum\n"
        f"FROM source"
    )


def _polity_neighbours_create(download: Download, catalog: str) -> str:
    polities = qualified(build_table(POLITIES), catalog)
    return (
        f"CREATE TABLE {qualified(build_table(POLITY_NEIGHBOURS), catalog)} "
        f"USING iceberg AS\n"
        f"WITH polities AS (\n"
        f"  SELECT adm0_a3, ST_MakeValid(ST_GeomFromWKB(geometry_wkb)) AS geometry\n"
        f"  FROM {polities}\n"
        f"),\n"
        f"pairs AS (\n"
        f"  SELECT a.adm0_a3 AS polity, b.adm0_a3 AS neighbour,\n"
        f"    ST_LengthSpheroid(\n"
        f"      ST_Intersection(ST_Boundary(a.geometry), ST_Boundary(b.geometry))\n"
        f"    ) AS shared_border_m\n"
        f"  FROM polities a JOIN polities b\n"
        f"    ON a.adm0_a3 < b.adm0_a3 AND ST_Intersects(a.geometry, b.geometry)\n"
        f")\n"
        f"SELECT polity, neighbour, shared_border_m,\n"
        f"  shared_border_m / 1000.0 AS shared_border_km,\n"
        f"  {_literal(download.version)} AS source_version,\n"
        f"  {_literal(download.checksum)} AS source_checksum\n"
        f"FROM pairs WHERE shared_border_m > 0"
    )


def _un_m49_create(staging: str) -> str:
    columns = ",\n  ".join(f"{column} STRING" for column in M49_COLUMNS)
    return f"CREATE TABLE {staging} (\n  {columns}\n) USING iceberg"


def _row_batches(
    rows: Sequence[Mapping[str, str]], size: int = 2000
) -> Iterator[list[tuple[str, ...]]]:
    for start in range(0, len(rows), size):
        yield [tuple(row[column] for column in M49_COLUMNS) for row in rows[start : start + size]]


def _clean(column: str) -> str:
    return f"trim(regexp_replace({column}, '\\\\p{{Cntrl}}', ''))"


def _priogrid_create(catalog: str) -> str:
    step = float(Priogrid.resolution)
    cells = (
        f"SELECT id AS gid,\n"
        f"    {Priogrid.origin_lon} + ((id - 1) % {Priogrid.columns}) * {step} AS min_lon,\n"
        f"    {Priogrid.origin_lat} + floor((id - 1) / {Priogrid.columns}) * {step} AS min_lat\n"
        f"  FROM range(1, {Priogrid.cell_count + 1})"
    )
    shaped = (
        f"shaped AS (\n"
        f"  SELECT gid, min_lon, min_lat, geometry, ST_GeomToGeography(geometry) AS geography,\n"
        f"    {_area_m2('geometry')} AS cell_m2\n"
        f"  FROM (\n"
        f"    SELECT gid, min_lon, min_lat,\n"
        f"      ST_PolygonFromEnvelope(min_lon, min_lat, min_lon + {step}, min_lat + {step}) AS geometry\n"
        f"    FROM cells\n"
        f"  ) c\n)"
    )
    overlaps = (
        f"overlaps AS (\n"
        f"  SELECT p.adm0_a3, s.gid,\n"
        f"    SUM({_overlap_m2('p.geography', 's.geography')}) AS overlap_m2,\n"
        f"    MAX(s.cell_m2) AS cell_m2\n"
        f"  FROM shaped s JOIN polities p ON ST_Intersects(p.geometry, s.geometry)\n"
        f"  GROUP BY p.adm0_a3, s.gid\n"
        f")"
    )
    shares = (
        "shares AS (\n"
        "  SELECT adm0_a3, gid, LEAST(overlap_m2, cell_m2) / 1000000.0 AS overlap_area_km2,\n"
        "    CASE WHEN cell_m2 > 0 THEN LEAST(overlap_m2 / cell_m2, 1.0) ELSE 0.0 END AS share\n"
        "  FROM overlaps WHERE overlap_m2 > 0\n"
        ")"
    )
    ranked = (
        "ranked AS (\n"
        "  SELECT *, row_number() OVER (PARTITION BY gid ORDER BY share DESC, adm0_a3) AS position\n"
        "  FROM shares\n"
        ")"
    )
    return (
        f"CREATE TABLE {qualified(build_table(POLITY_PRIOGRID), catalog)} USING iceberg AS\n"
        f"WITH cells AS (\n  {cells}\n),\n{_polities_cte(catalog)},\n{shaped},\n"
        f"{overlaps},\n{shares},\n{ranked}\n"
        f"SELECT c.gid,\n"
        f"  c.min_lat + {step} / 2 AS centroid_lat,\n"
        f"  c.min_lon + {step} / 2 AS centroid_lon,\n"
        f"  r.adm0_a3, r.overlap_area_km2, r.share,\n"
        f"  COALESCE(r.position = 1, false) AS is_dominant\n"
        f"FROM cells c LEFT JOIN ranked r ON c.gid = r.gid"
    )


def _h3_create(catalog: str, resolution: int) -> str:
    domain = qualified(h3_cells(resolution), catalog)
    shaped = (
        "shaped AS (\n"
        "  SELECT h3_index, geometry,\n"
        f"    {_area_m2('geometry')} AS cell_m2,\n"
        "    ST_XMax(ST_Envelope(geometry)) - ST_XMin(ST_Envelope(geometry)) > 180 AS wrapped\n"
        "  FROM (\n"
        "    SELECT h3_index, element_at(ST_H3ToGeom(array(h3_index)), 1) AS geometry\n"
        "    FROM domain\n"
        "  ) c\n)"
    )
    valid = (
        "valid AS (\n"
        "  SELECT h3_index, geometry, wrapped, cell_m2,\n"
        "    ST_GeomToGeography(geometry) AS geography\n"
        "  FROM shaped WHERE ST_IsValid(geometry)\n"
        ")"
    )
    overlap = _overlap_m2("p.geography", "v.geography")
    overlaps = (
        "overlaps AS (\n"
        "  SELECT adm0_a3, h3_index, SUM(overlap_m2) AS overlap_m2,\n"
        "    MAX(cell_m2) AS cell_m2\n"
        "  FROM (\n"
        "    SELECT p.adm0_a3, v.h3_index,\n"
        f"      {overlap} AS overlap_m2, v.cell_m2\n"
        "    FROM valid v JOIN polities p\n"
        "      ON NOT v.wrapped AND ST_Intersects(p.geometry, v.geometry)\n"
        "    UNION ALL\n"
        "    SELECT p.adm0_a3, v.h3_index,\n"
        f"      {overlap} AS overlap_m2, v.cell_m2\n"
        "    FROM valid v CROSS JOIN polities p\n"
        "    WHERE v.wrapped AND ST_Intersects(p.geography, v.geography)\n"
        "  ) parts\n"
        "  GROUP BY adm0_a3, h3_index\n"
        ")"
    )
    shares = (
        "shares AS (\n"
        "  SELECT adm0_a3, h3_index, LEAST(overlap_m2, cell_m2) / 1000000.0 AS overlap_area_km2,\n"
        "    CASE WHEN cell_m2 > 0 THEN LEAST(overlap_m2 / cell_m2, 1.0) ELSE 0.0 END AS share\n"
        "  FROM overlaps WHERE overlap_m2 > 0\n"
        ")"
    )
    ranked = (
        "ranked AS (\n"
        "  SELECT *, row_number() OVER (\n"
        "    PARTITION BY h3_index ORDER BY share DESC, adm0_a3\n"
        "  ) AS position\n"
        "  FROM shares\n"
        ")"
    )
    return (
        f"CREATE TABLE {qualified(build_table(polity_h3(resolution)), catalog)} USING iceberg AS\n"
        f"WITH {_polities_cte(catalog)},\n"
        f"domain AS (SELECT h3_index FROM {domain}),\n"
        f"{shaped},\n{valid},\n{overlaps},\n{shares},\n{ranked}\n"
        f"SELECT d.h3_index, {resolution} AS resolution, r.adm0_a3,\n"
        f"  r.overlap_area_km2, r.share, COALESCE(r.position = 1, false) AS is_dominant\n"
        f"FROM domain d LEFT JOIN ranked r ON d.h3_index = r.h3_index"
    )


def _h3_coarse_create(catalog: str, resolution: int, staging: str, base: str) -> str:
    domain = qualified(h3_cells(resolution), catalog)
    return (
        f"CREATE TABLE {staging} USING iceberg AS\n"
        "WITH overlaps AS (\n"
        "  SELECT m.parent_index AS h3_index, b.adm0_a3,\n"
        "    SUM(b.overlap_area_km2) AS overlap_area_km2\n"
        f"  FROM {base} b JOIN h3_parent_map m ON b.h3_index = m.h3_index\n"
        "  WHERE b.adm0_a3 IS NOT NULL AND b.overlap_area_km2 > 0\n"
        "  GROUP BY m.parent_index, b.adm0_a3\n"
        "),\n"
        "areas AS (\n"
        "  SELECT h3_index,\n"
        "    ST_AreaSpheroid(element_at(ST_H3ToGeom(array(h3_index)), 1)) / 1000000.0 AS cell_km2\n"
        f"  FROM {domain}\n"
        "),\n"
        "shares AS (\n"
        "  SELECT o.h3_index, o.adm0_a3,\n"
        "    LEAST(o.overlap_area_km2, a.cell_km2) AS overlap_area_km2,\n"
        "    CASE WHEN a.cell_km2 > 0\n"
        "      THEN LEAST(o.overlap_area_km2 / a.cell_km2, 1.0) ELSE 0.0 END AS share\n"
        "  FROM overlaps o JOIN areas a ON o.h3_index = a.h3_index\n"
        "),\n"
        "ranked AS (\n"
        "  SELECT *, row_number() OVER (\n"
        "    PARTITION BY h3_index ORDER BY share DESC, adm0_a3\n"
        "  ) AS position\n"
        "  FROM shares\n"
        ")\n"
        f"SELECT d.h3_index, {resolution} AS resolution, r.adm0_a3,\n"
        "  r.overlap_area_km2, r.share, COALESCE(r.position = 1, false) AS is_dominant\n"
        f"FROM {domain} d LEFT JOIN ranked r ON d.h3_index = r.h3_index"
    )


@cache
def _parent_map_rows(resolution: int) -> tuple[tuple[int, int], ...]:
    """Return ``(r03_cell, parent_cell)`` pairs for each r03 cell."""
    rows: list[tuple[int, int]] = []
    for base in sorted(h3.get_res0_cells()):
        for cell in h3.uncompact_cells({base}, DERIVED_BASE_RESOLUTION):
            parent = h3.cell_to_parent(cell, resolution)
            rows.append((int(h3.str_to_int(cell)), int(h3.str_to_int(parent))))
    return tuple(rows)


def _assignment_create(catalog: str, resolution: int, assignment: str) -> str:
    covered = (
        "covered AS (\n"
        "  SELECT p.adm0_a3, cell\n"
        "  FROM (SELECT adm0_a3, geometry FROM polities WHERE adm0_a3 <> 'ATA') p\n"
        f"  LATERAL VIEW explode(ST_H3CellIDs(p.geometry, {resolution}, false)) t AS cell\n"
        ")"
    )
    ranked = (
        "ranked AS (\n"
        "  SELECT adm0_a3, cell AS h3_index,\n"
        "    row_number() OVER (PARTITION BY cell ORDER BY adm0_a3) AS position\n"
        "  FROM covered\n"
        ")"
    )
    return (
        f"CREATE TABLE {assignment} USING iceberg AS\n"
        f"WITH {_polities_cte(catalog)},\n{covered},\n{ranked}\n"
        f"SELECT h3_index, adm0_a3, position = 1 AS is_dominant FROM ranked"
    )


def _membership_join(catalog: str, resolution: int, staging: str, assignment: str) -> str:
    domain = qualified(h3_cells(resolution), catalog)
    return (
        f"CREATE TABLE {staging} USING iceberg AS\n"
        f"SELECT d.h3_index, {resolution} AS resolution, a.adm0_a3,\n"
        f"  CAST(NULL AS DOUBLE) AS overlap_area_km2, CAST(NULL AS DOUBLE) AS share,\n"
        f"  COALESCE(a.is_dominant, false) AS is_dominant\n"
        f"FROM (SELECT h3_index FROM {domain}) d\n"
        f"LEFT JOIN {assignment} a ON d.h3_index = a.h3_index"
    )


def _h3_staging_create(staging: str) -> str:
    return (
        f"CREATE TABLE {staging} (\n"
        "  h3_index LONG, resolution INT, adm0_a3 STRING,\n"
        "  overlap_area_km2 DOUBLE, share DOUBLE, is_dominant BOOLEAN\n"
        ") USING iceberg"
    )


def _h3_overlap_insert(
    catalog: str,
    resolution: int,
    staging: str,
    assignment: str,
    partition: tuple[int, int],
) -> str:
    bucket, buckets = partition
    filter_clause = f" WHERE pmod(xxhash64(h3_index), {buckets}) = {bucket}" if buckets > 1 else ""
    shaped = (
        "shaped AS (\n"
        "  SELECT h3_index, adm0_a3, is_dominant, geometry,\n"
        f"    {_area_m2('geometry')} AS cell_m2,\n"
        "    ST_XMax(ST_Envelope(geometry)) - ST_XMin(ST_Envelope(geometry)) > 180 AS wrapped\n"
        "  FROM (\n"
        "    SELECT h3_index, adm0_a3, is_dominant,\n"
        "      element_at(ST_H3ToGeom(array(h3_index)), 1) AS geometry\n"
        "    FROM candidates\n"
        "  ) c\n"
        ")"
    )
    valid = (
        "valid AS (\n"
        "  SELECT *, ST_GeomToGeography(geometry) AS geography\n"
        "  FROM shaped WHERE ST_IsValid(geometry)\n"
        ")"
    )
    measured = (
        "measured AS (\n"
        "  SELECT v.h3_index, v.adm0_a3, v.is_dominant,\n"
        f"    SUM({_overlap_m2('p.geography', 'v.geography')}) AS overlap_m2,\n"
        "    MAX(v.cell_m2) AS cell_m2\n"
        "  FROM valid v JOIN polities p\n"
        "    ON p.adm0_a3 = v.adm0_a3\n"
        "    AND (\n"
        "      (NOT v.wrapped AND ST_Intersects(p.geometry, v.geometry))\n"
        "      OR (v.wrapped AND ST_Intersects(p.geography, v.geography))\n"
        "    )\n"
        "  GROUP BY v.h3_index, v.adm0_a3, v.is_dominant\n"
        ")"
    )
    return (
        f"INSERT INTO {staging}\n"
        f"WITH {_polities_cte(catalog)},\n"
        f"candidates AS (\n"
        f"  SELECT h3_index, adm0_a3, is_dominant FROM {assignment}{filter_clause}\n"
        f"),\n{shaped},\n{valid},\n{measured}\n"
        f"SELECT h3_index, {resolution} AS resolution, adm0_a3,\n"
        "  LEAST(overlap_m2, cell_m2) / 1000000.0 AS overlap_area_km2,\n"
        "  CASE WHEN cell_m2 > 0 THEN LEAST(overlap_m2 / cell_m2, 1.0) ELSE 0.0 END AS share,\n"
        "  is_dominant\n"
        "FROM measured"
    )


def _h3_unassigned_insert(catalog: str, resolution: int, staging: str) -> str:
    domain = qualified(h3_cells(resolution), catalog)
    return (
        f"INSERT INTO {staging}\n"
        f"SELECT d.h3_index, {resolution} AS resolution,\n"
        "  CAST(NULL AS STRING) AS adm0_a3,\n"
        "  CAST(NULL AS DOUBLE) AS overlap_area_km2,\n"
        "  CAST(NULL AS DOUBLE) AS share, false AS is_dominant\n"
        f"FROM {domain} d LEFT JOIN {staging} s ON d.h3_index = s.h3_index\n"
        "WHERE s.h3_index IS NULL"
    )


def _bucket_count(spark: SparkLike, table: str) -> int:
    rows = spark.sql(f"SELECT count(*) AS n FROM {table}").collect()
    return max(1, (int(rows[0][0]) + _OVERLAP_CHUNK_ROWS - 1) // _OVERLAP_CHUNK_ROWS)


def _antarctica_batches(
    spark: SparkLike,
    catalog: str,
    resolution: int,
    *,
    size: int = 100_000,
) -> Iterator[list[tuple[int, str, bool]]]:
    """Yield Antarctic cells whose centroid lies inside the repaired geometry."""
    wkb = spark.sql(
        f"SELECT geometry_wkb FROM {qualified(POLITIES, catalog)} WHERE adm0_a3 = {_literal('ATA')}"
    ).collect()[0][0]
    outline = shapely.from_wkb(bytes(wkb))
    test = outline if isinstance(outline, Polygon) else shapely.unary_union(outline)
    batch: list[tuple[int, str, bool]] = []
    for west in range(-180, 180, 30):
        east = west + 30
        tile = h3.LatLngPoly(
            [
                (-90.0, float(west)),
                (-55.0, float(west)),
                (-55.0, float(east)),
                (-90.0, float(east)),
            ]
        )
        cells = h3.h3shape_to_cells(tile, resolution)
        points = [h3.cell_to_latlng(cell) for cell in cells]
        lons = [lon for _, lon in points]
        lats = [lat for lat, _ in points]
        inside = shapely.contains_xy(test, lons, lats)
        for cell, keep in zip(cells, inside, strict=True):
            if not keep:
                continue
            batch.append((int(h3.str_to_int(cell)), "ATA", True))
            if len(batch) >= size:
                yield batch
                batch = []
    if batch:
        yield batch


def _domain_batches(resolution: int, size: int = 100_000) -> Iterator[list[tuple[int, int]]]:
    """Yield every H3 cell at ``resolution`` in bounded batches."""
    batch: list[tuple[int, int]] = []
    for base in sorted(h3.get_res0_cells()):
        for cell in h3.uncompact_cells({base}, resolution):
            batch.append((int(h3.str_to_int(cell)), resolution))
            if len(batch) >= size:
                yield batch
                batch = []
    if batch:
        yield batch


def _polities_cte(catalog: str) -> str:
    return (
        f"polities AS (\n"
        f"  SELECT adm0_a3, part AS geometry, ST_GeomToGeography(part) AS geography\n"
        f"  FROM (\n"
        f"    SELECT adm0_a3, ST_MakeValid(ST_GeomFromWKB(geometry_wkb)) AS geometry\n"
        f"    FROM {qualified(POLITIES, catalog)}\n"
        f"  ) p\n"
        f"  LATERAL VIEW explode(ST_Dump(geometry)) t AS part\n)"
    )


def _builds_create(catalog: str) -> str:
    return (
        f"CREATE TABLE IF NOT EXISTS {qualified(BUILDS, catalog)} (\n"
        f"  kind STRING, resolution INT, run_id STRING, row_count BIGINT, built_at TIMESTAMP\n"
        f") USING iceberg"
    )


def _area_m2(expression: str) -> str:
    return f"ST_AreaSpheroid({expression})"


def _overlap_m2(left: str, right: str) -> str:
    """Measure two polygon geographies' overlap with a WGS84 ellipsoid area.

    Planar ``ST_Intersection`` joins antimeridian vertices the long way round
    and reads polar cells as their complement. Geography takes the short
    geodesic path; converting the result back keeps ``ST_AreaSpheroid``'s
    WGS84 area so Priogrid and H3 values share one basis.
    """
    return _area_m2(f"ST_GeogToGeometry(ST_Intersection({left}, {right}))")


def _literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"
