"""DataFrame access to the Iceberg spatial metadata and its time panels."""

# ruff: noqa: S608 - table names come from qualified identifiers and every
# literal is validated before it reaches the statement.

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Final

from vordb.errors import ValidationError
from vordb.metadata.tables import (
    POLITIES,
    POLITY_NEIGHBOURS,
    POLITY_PRIOGRID,
    UN_M49,
    h3_cells,
    polity_h3,
)
from vordb.retrievers.base import BaseRetriever
from vordb.retrievers.schemas import (
    H3_CELLS_SCHEMA,
    PRIOGRIDS_SCHEMA,
    UN_M49_SCHEMA,
    neighbours_schema,
    panel_schema,
    polities_schema,
)
from vordb.space import H3_MAX_RESOLUTION, Polity, Priogrid
from vordb.time import Time

if TYPE_CHECKING:
    from pyspark.sql import DataFrame

__all__ = ["MetadataRetriever"]

_DOMINANCE: Final = (
    "CASE WHEN a.adm0_a3 IS NOT NULL THEN coalesce(a.share, 1.0) END AS dominance_score"
)


class MetadataRetriever(BaseRetriever):
    """Read spatial metadata and build full-domain time panels."""

    def polities(self, *, with_neighbours: bool = True) -> DataFrame:
        """Return polity metadata, optionally with the neighbour list.

        Columns: `adm0_a3` (StringType(), required) Natural Earth adm0_a3 code; `name` (StringType(), nullable) Short polity name; `name_long` (StringType(), nullable) Long polity name; `formal_en` (StringType(), nullable) Formal English name; `sovereignt` (StringType(), nullable) Sovereign entity; `type` (StringType(), nullable) Natural Earth feature type;
        `iso_a2` (StringType(), nullable) Strict ISO 3166-1 alpha-2 code; `iso_a2_eh` (StringType(), nullable) ISO alpha-2 with exceptional handling; `iso_a3` (StringType(), nullable) Strict ISO 3166-1 alpha-3 code; `iso_a3_eh` (StringType(), nullable) ISO alpha-3 with exceptional handling; `iso_n3` (StringType(), nullable) ISO 3166-1 numeric code; `iso_n3_eh` (StringType(), nullable) ISO numeric code with exceptional handling;
        `un_a3` (StringType(), nullable) UN M49 numeric code; `wb_a2` (StringType(), nullable) World Bank alpha-2 code; `wb_a3` (StringType(), nullable) World Bank alpha-3 code; `continent` (StringType(), nullable) Continent; `region_un` (StringType(), nullable) UN region; `subregion` (StringType(), nullable) UN subregion;
        `region_wb` (StringType(), nullable) World Bank region; `geometry_wkb` (BinaryType(), nullable) Repaired polygon as WKB; `bbox_min_lon` (DoubleType(), nullable) Bounding-box minimum longitude; `bbox_min_lat` (DoubleType(), nullable) Bounding-box minimum latitude; `bbox_max_lon` (DoubleType(), nullable) Bounding-box maximum longitude; `bbox_max_lat` (DoubleType(), nullable) Bounding-box maximum latitude;
        `area_km2` (DoubleType(), nullable) Geodesic area in square kilometres; `source_version` (StringType(), nullable) Natural Earth release; `source_checksum` (StringType(), nullable) Source archive SHA-256; `neighbours` (ArrayType(StringType(), False), required) Neighbour adm0_a3 codes when with_neighbours=True; `neighbour_count` (IntegerType(), required) Number of neighbouring polities when with_neighbours=True;
        """
        table = self.table(POLITIES)
        if not with_neighbours:
            return self.checked(self.read(POLITIES), polities_schema(with_neighbours=False))
        neighbours = self.table(POLITY_NEIGHBOURS)
        frame = self.sql(
            f"SELECT p.*, "
            f"coalesce(n.neighbours, array()) AS neighbours, "
            f"cast(coalesce(n.neighbour_count, 0) AS INT) AS neighbour_count "
            f"FROM {table} p LEFT JOIN ("
            f"SELECT adm0_a3, sort_array(collect_list(neighbour)) AS neighbours, "
            f"count(*) AS neighbour_count FROM ("
            f"SELECT polity AS adm0_a3, neighbour FROM {neighbours} "
            f"UNION ALL SELECT neighbour AS adm0_a3, polity FROM {neighbours}"
            f") GROUP BY adm0_a3"
            f") n ON p.adm0_a3 = n.adm0_a3"
        )
        return self.checked(frame, polities_schema(with_neighbours=True))

    def un_m49(self) -> DataFrame:
        """Return the UN M49 table.

        Columns: `global_code` (StringType(), nullable) Global M49 code; `global_name` (StringType(), nullable) Global name; `region_code` (StringType(), nullable) Region M49 code; `region_name` (StringType(), nullable) Region name; `subregion_code` (StringType(), nullable) Sub-region M49 code; `subregion_name` (StringType(), nullable) Sub-region name;
        `intermediate_region_code` (StringType(), nullable) Intermediate region M49 code; `intermediate_region_name` (StringType(), nullable) Intermediate region name; `country_name` (StringType(), nullable) Country or area name; `m49_code` (StringType(), required) M49 numeric code; `iso_a2` (StringType(), nullable) ISO alpha-2 code; `iso_a3` (StringType(), nullable) ISO alpha-3 code;
        `ldc` (StringType(), nullable) Least Developed Country flag; `lldc` (StringType(), nullable) Land Locked Developing Country flag; `sids` (StringType(), nullable) Small Island Developing State flag;
        """
        return self.checked(self.read(UN_M49), UN_M49_SCHEMA)

    def priogrids(self) -> DataFrame:
        """Return all 259,200 PRIO-GRID cells with centroid and geometry.

        Columns: `gid` (LongType(), required) PRIO-GRID cell id; `row` (IntegerType(), required) One-based row from the south; `col` (IntegerType(), required) One-based column from the west; `resolution` (DoubleType(), required) Cell size in degrees; `centroid_lat` (DoubleType(), required) Cell centroid latitude; `centroid_lon` (DoubleType(), required) Cell centroid longitude;
        `geometry` (StringType(), required) Cell boundary as WKT;
        """
        step = float(Priogrid.resolution)
        columns = Priogrid.columns
        origin_lat = Priogrid.origin_lat
        origin_lon = Priogrid.origin_lon
        frame = self.sql(
            f"SELECT id AS gid,\n"
            f"  cast(floor((id - 1) / {columns}) AS INT) + 1 AS row,\n"
            f"  cast((id - 1) % {columns} AS INT) + 1 AS col,\n"
            f"  cast({step} AS DOUBLE) AS resolution,\n"
            f"  cast({origin_lat} + (floor((id - 1) / {columns}) + 0.5) * {step} AS DOUBLE) AS centroid_lat,\n"
            f"  cast({origin_lon} + ((id - 1) % {columns} + 0.5) * {step} AS DOUBLE) AS centroid_lon,\n"
            f"  ST_AsText(ST_PolygonFromEnvelope(\n"
            f"    {origin_lon} + ((id - 1) % {columns}) * {step},\n"
            f"    {origin_lat} + floor((id - 1) / {columns}) * {step},\n"
            f"    {origin_lon} + ((id - 1) % {columns} + 1) * {step},\n"
            f"    {origin_lat} + (floor((id - 1) / {columns}) + 1) * {step}\n"
            f"  )) AS geometry\n"
            f"FROM range(1, {Priogrid.cell_count + 1})"
        )
        return self.checked(frame, PRIOGRIDS_SCHEMA)

    def h3_cells(self, resolution: int) -> DataFrame:
        """Return the full H3 domain of one resolution.

        Columns: `h3_index` (LongType(), required) H3 cell index; `resolution` (IntegerType(), required) H3 resolution;
        """
        return self.checked(self.read(h3_cells(resolution)), H3_CELLS_SCHEMA)

    def priogrid_polity_assignments(
        self,
        start: Time,
        end: Time,
        *,
        include_unassigned: bool = True,
    ) -> DataFrame:
        """Return the dominant polity panel over the full PRIO-GRID domain.

        Columns: `gid` (LongType(), required) PRIO-GRID cell id; `centroid_lat` (DoubleType(), required) Cell centroid latitude; `centroid_lon` (DoubleType(), required) Cell centroid longitude; `resolution` (DoubleType(), required) Cell size in degrees; `adm0_a3` (StringType(), nullable) Dominant polity code; `share` (DoubleType(), nullable) Polity area share;
        `is_dominant` (BooleanType(), nullable) Whether this polity dominates the cell; `overlap_area_km2` (DoubleType(), nullable) Polity overlap area in square kilometres; `dominance_score` (DoubleType(), nullable) Dominant share, or 1.0 for membership-only rows;

        Time columns: `year_id` (LongType(), nullable) Year id; `month` (LongType(), nullable) Month number, 1-12; `month_id` (LongType(), nullable) Month id from 1980; `iso_week_year` (LongType(), nullable) ISO week-numbering year; `iso_week` (LongType(), nullable) ISO week number, 1-53; `week_id` (LongType(), nullable) ISO week id from 1980;
        `day` (LongType(), nullable) Day of month; `day_id` (LongType(), nullable) Day id from 1980-01-01; `precision` (StringType(), required) Time precision of the panel key;
        """
        return self._full_domain_panel(
            start,
            end,
            include_unassigned,
            cells=self._priogrid_cells(),
            assignments=(
                f"(SELECT adm0_a3, gid, share, is_dominant, overlap_area_km2 "
                f"FROM {self.table(POLITY_PRIOGRID)} "
                f"WHERE is_dominant AND adm0_a3 IS NOT NULL) a"
            ),
            cell_select="c.gid, c.centroid_lat, c.centroid_lon, c.resolution",
            key="gid",
            schema=panel_schema("priogrid_polity_assignments", start.precision),
        )

    def h3_polity_assignments(
        self,
        resolution: int,
        start: Time,
        end: Time,
        *,
        include_unassigned: bool = True,
    ) -> DataFrame:
        """Return the dominant polity panel over the full H3 domain.

        Columns: `h3_index` (LongType(), required) H3 cell index; `resolution` (IntegerType(), required) H3 resolution; `adm0_a3` (StringType(), nullable) Dominant polity code; `share` (DoubleType(), nullable) Polity area share; `is_dominant` (BooleanType(), nullable) Whether this polity dominates the cell; `overlap_area_km2` (DoubleType(), nullable) Polity overlap area in square kilometres;
        `dominance_score` (DoubleType(), nullable) Dominant share, or 1.0 for membership-only rows;

        Time columns: `year_id` (LongType(), nullable) Year id; `month` (LongType(), nullable) Month number, 1-12; `month_id` (LongType(), nullable) Month id from 1980; `iso_week_year` (LongType(), nullable) ISO week-numbering year; `iso_week` (LongType(), nullable) ISO week number, 1-53; `week_id` (LongType(), nullable) ISO week id from 1980;
        `day` (LongType(), nullable) Day of month; `day_id` (LongType(), nullable) Day id from 1980-01-01; `precision` (StringType(), required) Time precision of the panel key;
        """
        if not 0 <= resolution <= H3_MAX_RESOLUTION:
            raise ValidationError(f"H3 resolution must be 0-{H3_MAX_RESOLUTION}, got {resolution}")
        return self._full_domain_panel(
            start,
            end,
            include_unassigned,
            cells=f"{self.table(h3_cells(resolution))} c",
            assignments=(
                f"(SELECT adm0_a3, h3_index, share, is_dominant, overlap_area_km2 "
                f"FROM {self.table(polity_h3(resolution))} "
                f"WHERE is_dominant AND adm0_a3 IS NOT NULL) a"
            ),
            cell_select="c.h3_index, c.resolution",
            key="h3_index",
            schema=panel_schema("h3_polity_assignments", start.precision),
        )

    def polity_priogrids(
        self,
        adm0_a3: str,
        start: Time,
        end: Time,
    ) -> DataFrame:
        """Return one polity's dominant PRIO-GRID cells over time.

        Columns: `adm0_a3` (StringType(), required) Polity code; `gid` (LongType(), required) PRIO-GRID cell id; `share` (DoubleType(), nullable) Polity area share; `is_dominant` (BooleanType(), nullable) Whether this polity dominates the cell; `overlap_area_km2` (DoubleType(), nullable) Polity overlap area in square kilometres; `dominance_score` (DoubleType(), nullable) Dominant share, or 1.0 for membership-only rows;

        Time columns: `year_id` (LongType(), nullable) Year id; `month` (LongType(), nullable) Month number, 1-12; `month_id` (LongType(), nullable) Month id from 1980; `iso_week_year` (LongType(), nullable) ISO week-numbering year; `iso_week` (LongType(), nullable) ISO week number, 1-53; `week_id` (LongType(), nullable) ISO week id from 1980;
        `day` (LongType(), nullable) Day of month; `day_id` (LongType(), nullable) Day id from 1980-01-01; `precision` (StringType(), required) Time precision of the panel key;
        """
        code = Polity(adm0_a3=adm0_a3).adm0_a3
        self.time_key(start, end)
        frame = self.sql(
            f"SELECT adm0_a3, gid, share, is_dominant, overlap_area_km2,\n"
            f"  CASE WHEN adm0_a3 IS NOT NULL THEN coalesce(share, 1.0) END "
            f"AS dominance_score\n"
            f"FROM {self.table(POLITY_PRIOGRID)} "
            f"WHERE adm0_a3 = {_literal(code)} AND is_dominant"
        )
        return self.checked(
            self.with_time(frame, start, end),
            panel_schema("polity_priogrids", start.precision),
        )

    def polity_h3(
        self,
        adm0_a3: str,
        resolution: int,
        start: Time,
        end: Time,
    ) -> DataFrame:
        """Return one polity's dominant H3 cells over time.

        Columns: `adm0_a3` (StringType(), required) Polity code; `h3_index` (LongType(), required) H3 cell index; `resolution` (IntegerType(), required) H3 resolution; `share` (DoubleType(), nullable) Polity area share; `is_dominant` (BooleanType(), nullable) Whether this polity dominates the cell; `overlap_area_km2` (DoubleType(), nullable) Polity overlap area in square kilometres;
        `dominance_score` (DoubleType(), nullable) Dominant share, or 1.0 for membership-only rows;

        Time columns: `year_id` (LongType(), nullable) Year id; `month` (LongType(), nullable) Month number, 1-12; `month_id` (LongType(), nullable) Month id from 1980; `iso_week_year` (LongType(), nullable) ISO week-numbering year; `iso_week` (LongType(), nullable) ISO week number, 1-53; `week_id` (LongType(), nullable) ISO week id from 1980;
        `day` (LongType(), nullable) Day of month; `day_id` (LongType(), nullable) Day id from 1980-01-01; `precision` (StringType(), required) Time precision of the panel key;
        """
        if not 0 <= resolution <= H3_MAX_RESOLUTION:
            raise ValidationError(f"H3 resolution must be 0-{H3_MAX_RESOLUTION}, got {resolution}")
        code = Polity(adm0_a3=adm0_a3).adm0_a3
        self.time_key(start, end)
        frame = self.sql(
            f"SELECT adm0_a3, h3_index, resolution, share, is_dominant, overlap_area_km2,\n"
            f"  CASE WHEN adm0_a3 IS NOT NULL THEN coalesce(share, 1.0) END "
            f"AS dominance_score\n"
            f"FROM {self.table(polity_h3(resolution))} "
            f"WHERE adm0_a3 = {_literal(code)} AND is_dominant"
        )
        return self.checked(
            self.with_time(frame, start, end),
            panel_schema("polity_h3", start.precision),
        )

    def polity_neighbours(
        self,
        adm0_a3: str | None = None,
        start: Time | None = None,
        end: Time | None = None,
    ) -> DataFrame:
        """Return polity neighbour pairs, optionally as a time panel.

        Columns: `polity` (StringType(), required) Polity code; `neighbour` (StringType(), required) Neighbouring polity code; `shared_border_m` (DoubleType(), required) Shared border length in metres; `shared_border_km` (DoubleType(), required) Shared border length in kilometres; `source_version` (StringType(), nullable) Natural Earth release; `source_checksum` (StringType(), nullable) Source archive SHA-256;

        Time columns: `year_id` (LongType(), nullable) Year id; `month` (LongType(), nullable) Month number, 1-12; `month_id` (LongType(), nullable) Month id from 1980; `iso_week_year` (LongType(), nullable) ISO week-numbering year; `iso_week` (LongType(), nullable) ISO week number, 1-53; `week_id` (LongType(), nullable) ISO week id from 1980;
        `day` (LongType(), nullable) Day of month; `day_id` (LongType(), nullable) Day id from 1980-01-01; `precision` (StringType(), required) Time precision of the panel key;
        """
        if (start is None) != (end is None):
            raise ValidationError("Provide both start and end, or neither")
        table = self.table(POLITY_NEIGHBOURS)
        if adm0_a3 is None:
            frame = self.read(POLITY_NEIGHBOURS)
        else:
            code = Polity(adm0_a3=adm0_a3).adm0_a3
            frame = self.sql(
                f"SELECT * FROM {table} "
                f"WHERE polity = {_literal(code)} OR neighbour = {_literal(code)}"
            )
        if start is not None and end is not None:
            self.time_key(start, end)
            return self.checked(
                self.with_time(frame, start, end),
                neighbours_schema(start.precision),
            )
        return self.checked(frame, neighbours_schema(None))

    def _full_domain_panel(  # noqa: PLR0913 - one keyword per SQL fragment
        self,
        start: Time,
        end: Time,
        include_unassigned: bool,
        *,
        cells: str,
        assignments: str,
        cell_select: str,
        key: str,
        schema: Any,
    ) -> DataFrame:
        join = "LEFT JOIN" if include_unassigned else "JOIN"
        self.time_key(start, end)
        frame = self.sql(
            f"SELECT {cell_select},\n"
            f"  a.adm0_a3, a.share, a.is_dominant, a.overlap_area_km2,\n"
            f"  {_DOMINANCE}\n"
            f"FROM {cells} {join} {assignments} ON c.{key} = a.{key}"
        )
        return self.checked(self.with_time(frame, start, end), schema)

    def _priogrid_cells(self) -> str:
        step = float(Priogrid.resolution)
        columns = Priogrid.columns
        origin_lat = Priogrid.origin_lat
        origin_lon = Priogrid.origin_lon
        return (
            f"(SELECT id AS gid,\n"
            f"  cast({step} AS DOUBLE) AS resolution,\n"
            f"  cast({origin_lat} + (floor((id - 1) / {columns}) + 0.5) * {step} AS DOUBLE) AS centroid_lat,\n"
            f"  cast({origin_lon} + ((id - 1) % {columns} + 0.5) * {step} AS DOUBLE) AS centroid_lon\n"
            f" FROM range(1, {Priogrid.cell_count + 1})) c"
        )


def _literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"
