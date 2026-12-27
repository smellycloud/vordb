"""Bulk-create the graph's spatial vertices and polity-to-cell edges.

The graph normally learns its spatial layer from ``Data`` writes. This module
pre-populates the same vertex types, then connects each polity to the cells it
covers with ``located_in`` edges that carry the Iceberg ``share`` and
``is_dominant`` values.

Every ``H3Cell`` carries its resolution, centroid and WKT boundary. Sedona
computes the geometry from the H3 index in Spark, so the bulk path and the
``Data`` write path store the same shape.
"""

# ruff: noqa: S608 - every identifier comes from vordb.metadata.tables.qualified.

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from tqdm.auto import tqdm

from vordb.errors import ValidationError
from vordb.graph.client import GraphExecutor
from vordb.graph.cypher import (
    DELETE_POLITY_H3_EDGES,
    DELETE_POLITY_PRIOGRID_EDGES,
    POLITY_H3_EDGES,
    POLITY_PRIOGRID_EDGES,
    UPSERT_H3,
    UPSERT_POLITY,
    UPSERT_PRIOGRID,
)
from vordb.metadata.build import SparkLike
from vordb.metadata.tables import (
    POLITIES,
    POLITY_NEIGHBOURS,
    POLITY_PRIOGRID,
    h3_cells,
    polity_h3,
    qualified,
)
from vordb.space import H3_MAX_RESOLUTION, Priogrid

_POLITY_COLUMNS: Final[tuple[str, ...]] = (
    "adm0_a3",
    "name",
    "name_long",
    "formal_en",
    "sovereignt",
    "type",
    "iso_a2",
    "iso_a2_eh",
    "iso_a3",
    "iso_a3_eh",
    "un_a3",
    "iso_n3",
    "wb_a2",
    "wb_a3",
    "continent",
    "region_un",
    "subregion",
    "region_wb",
    "bbox_min_lon",
    "bbox_min_lat",
    "bbox_max_lon",
    "bbox_max_lat",
    "area_km2",
)
_POLITY_INGEST_COLUMNS: Final[tuple[str, ...]] = (
    *_POLITY_COLUMNS,
    "neighbours",
    "neighbour_count",
)
_INVALID_TEXT: Final = frozenset({"", "-99", "-099"})
_H3_CHUNK_ROWS: Final = 1_000_000

__all__ = ["GraphIngester", "IngestResult"]


@dataclass(frozen=True, slots=True)
class IngestResult:
    """Outcome of one ingest run."""

    kind: str
    count: int
    resolution: int | None = None
    unit: str = "vertices"


_EDGE_FETCH_ROWS: Final = 20_000
"""Edge rows fetched per Spark collect or stream; bounds Connect operation age."""


class GraphIngester:
    """Create spatial vertices and their polity-to-cell edges in batches."""

    def __init__(
        self,
        client: GraphExecutor,
        spark: SparkLike | None = None,
        *,
        catalog: str = "vordb",
        batch_size: int = 10_000,
        edge_batch_size: int = 5_000,
    ) -> None:
        """Bind the graph client, the optional Spark session and the batch sizes.

        Raises:
            ValidationError: The catalog is empty or the batch size is not positive.
        """
        if not catalog:
            raise ValidationError("catalog must not be empty")
        if batch_size < 1:
            raise ValidationError(f"batch_size must be positive, got {batch_size}")
        if edge_batch_size < 1:
            raise ValidationError(f"edge_batch_size must be positive, got {edge_batch_size}")
        self._client = client
        self._spark = spark
        self._catalog = catalog
        self._batch_size = batch_size
        self._edge_batch_size = edge_batch_size

    def ingest_polities(self) -> list[IngestResult]:
        """Create every ``Polity`` vertex from ``metadata.polities``.

        Raises:
            ValidationError: The Spark session or the table is missing.
        """
        table = qualified(POLITIES, self._catalog)
        neighbours = qualified(POLITY_NEIGHBOURS, self._catalog)
        columns = ", ".join(f"p.{column}" for column in _POLITY_COLUMNS)
        hint = _build_hint("polities", table)
        statement = (
            f"SELECT {columns}, "
            f"coalesce(n.neighbours, array()) AS neighbours, "
            f"coalesce(n.neighbour_count, 0) AS neighbour_count "
            f"FROM {table} p LEFT JOIN ("
            f"SELECT adm0_a3, sort_array(collect_list(neighbour)) AS neighbours, "
            f"count(*) AS neighbour_count FROM ("
            f"SELECT polity AS adm0_a3, neighbour FROM {neighbours} "
            f"UNION ALL SELECT neighbour AS adm0_a3, polity FROM {neighbours}"
            f") GROUP BY adm0_a3"
            f") n ON p.adm0_a3 = n.adm0_a3"
        )
        rows = [_polity_properties(_row_dict(row)) for row in self._collect(statement, hint)]
        if not rows:
            raise ValidationError(hint)
        written = 0
        with tqdm(
            total=len(rows),
            desc="Polities",
            unit="vertex",
            unit_scale=True,
            disable=None,
        ) as progress:
            for batch in _chunks(rows, self._batch_size):
                self._client.command(UPSERT_POLITY, {"rows": batch})
                written += len(batch)
                progress.update(len(batch))
        return [IngestResult("polities", written)]

    def ingest_priogrid(self) -> list[IngestResult]:
        """Create ``Priogrid`` vertices, then the dominant polity edges.

        Raises:
            ValidationError: The graph has no polities, or the Iceberg
                assignment table is missing or empty.
        """
        self._require_polities()
        table = qualified(POLITY_PRIOGRID, self._catalog)
        hint = _build_hint("priogrid", table)
        self._require_assignments(table, hint)
        total = Priogrid.cell_count
        written = 0
        with tqdm(
            total=total,
            desc="Priogrid",
            unit="vertex",
            unit_scale=True,
            disable=None,
        ) as progress:
            for batch in _priogrid_batches(self._batch_size):
                self._client.command(UPSERT_PRIOGRID, {"rows": batch})
                written += len(batch)
                progress.update(len(batch))
        return [
            IngestResult("priogrid", written),
            self._ingest_polity_priogrid_edges(),
        ]

    def ingest_h3(self, resolution: int) -> list[IngestResult]:
        """Create one H3 resolution, then the dominant polity edges.

        Raises:
            ValidationError: The resolution is outside 0-6, the graph has no
                polities, or an Iceberg table is missing or empty.
        """
        if not 0 <= resolution <= H3_MAX_RESOLUTION:
            raise ValidationError(f"H3 resolution must be 0-{H3_MAX_RESOLUTION}, got {resolution}")
        self._require_polities()
        domain = qualified(h3_cells(resolution), self._catalog)
        domain_hint = _build_hint("h3", domain, resolution)
        if self._count(domain, hint=domain_hint) < 1:
            raise ValidationError(domain_hint)
        assignments = qualified(polity_h3(resolution), self._catalog)
        assignment_hint = _build_hint("h3", assignments, resolution)
        self._require_assignments(assignments, assignment_hint)

        total = self._count(qualified(h3_cells(resolution), self._catalog))
        written = 0
        batch: list[dict[str, Any]] = []
        buckets = _h3_buckets(total)
        with tqdm(
            total=total,
            desc=f"H3 r{resolution:02d}",
            unit="vertex",
            unit_scale=True,
            disable=None,
        ) as progress:
            for bucket in range(buckets):
                # Spark caps one action's serialized result at
                # spark.driver.maxResultSize (1 GiB). 14.1M r06 rows with WKT
                # geometry are ~4.5 GiB, so read one bucket at a time.
                where = (
                    f" WHERE pmod(xxhash64(h3_index), {buckets}) = {bucket}" if buckets > 1 else ""
                )
                statement = (
                    "SELECT h3_index, resolution, "
                    "ST_Y(ST_Centroid(geom)) AS centroid_lat, "
                    "ST_X(ST_Centroid(geom)) AS centroid_lon, "
                    "ST_AsText(geom) AS geometry "
                    "FROM (SELECT h3_index, resolution, "
                    f"ST_H3ToGeom(array(h3_index))[0] AS geom FROM {domain}{where})"
                )
                for row in self._spark_required().sql(statement).toLocalIterator():
                    batch.append(
                        {
                            "h3_index": int(row["h3_index"]),
                            "resolution": int(row["resolution"]),
                            "centroid_lat": float(row["centroid_lat"]),
                            "centroid_lon": float(row["centroid_lon"]),
                            "geometry": row["geometry"],
                        }
                    )
                    if len(batch) >= self._batch_size:
                        self._client.command(UPSERT_H3, {"rows": batch})
                        written += len(batch)
                        progress.update(len(batch))
                        batch = []
                if batch:
                    self._client.command(UPSERT_H3, {"rows": batch})
                    written += len(batch)
                    progress.update(len(batch))
        return [
            IngestResult("h3", written, resolution),
            self._ingest_polity_h3_edges(resolution),
        ]

    def ingest_h3_edges(self, resolution: int) -> IngestResult:
        """Rebuild one resolution's dominant polity edges without touching cells.

        Raises:
            ValidationError: The resolution is outside 0-6, the graph has no
                polities, or an Iceberg table is missing or empty.
        """
        if not 0 <= resolution <= H3_MAX_RESOLUTION:
            raise ValidationError(f"H3 resolution must be 0-{H3_MAX_RESOLUTION}, got {resolution}")
        self._require_polities()
        table = qualified(polity_h3(resolution), self._catalog)
        hint = _build_hint("h3", table, resolution)
        self._require_assignments(table, hint)
        return self._ingest_polity_h3_edges(resolution)

    def ingest_all(self, resolutions: Sequence[int]) -> list[IngestResult]:
        """Ingest polities, then PRIO-GRID and each H3 level with their edges."""
        results = self.ingest_polities()
        results.extend(self.ingest_priogrid())
        for resolution in resolutions:
            results.extend(self.ingest_h3(resolution))
        return results

    def _ingest_polity_priogrid_edges(self) -> IngestResult:
        table = qualified(POLITY_PRIOGRID, self._catalog)
        return self._ingest_edges(
            table=table,
            where="is_dominant AND adm0_a3 IS NOT NULL",
            select="adm0_a3, gid, share, is_dominant, overlap_area_km2",
            statement=POLITY_PRIOGRID_EDGES,
            delete_statement=DELETE_POLITY_PRIOGRID_EDGES,
            chunk_column="gid",
            kind="polity_priogrid",
            description="Polity-Priogrid",
            hint=_build_hint("priogrid", table),
        )

    def _ingest_polity_h3_edges(self, resolution: int) -> IngestResult:
        table = qualified(polity_h3(resolution), self._catalog)
        return self._ingest_edges(
            table=table,
            where="is_dominant AND adm0_a3 IS NOT NULL",
            select="adm0_a3, h3_index, resolution, share, is_dominant, overlap_area_km2",
            statement=POLITY_H3_EDGES,
            delete_statement=DELETE_POLITY_H3_EDGES.format(resolution=resolution),
            sql_delete=True,
            chunk_column="h3_index",
            kind="polity_h3",
            description=f"Polity-H3 r{resolution:02d}",
            resolution=resolution,
            hint=_build_hint("h3", table, resolution),
        )

    def _ingest_edges(  # noqa: PLR0913 - one keyword per SQL fragment
        self,
        *,
        table: str,
        where: str,
        select: str,
        statement: str,
        delete_statement: str,
        chunk_column: str,
        kind: str,
        description: str,
        hint: str,
        resolution: int | None = None,
        delete_params: dict[str, Any] | None = None,
        sql_delete: bool = False,
    ) -> IngestResult:
        total = self._count(table, where, hint=hint)
        if total < 1:
            raise ValidationError(hint)
        if sql_delete:
            self._client.sql(delete_statement)
        else:
            self._client.command(delete_statement, delete_params)
        written = 0
        batch: list[dict[str, Any]] = []
        buckets = max(1, (total + _EDGE_FETCH_ROWS - 1) // _EDGE_FETCH_ROWS)
        with tqdm(
            total=total,
            desc=description,
            unit="edge",
            unit_scale=True,
            disable=None,
        ) as progress:
            for bucket in range(buckets):
                bucket_filter = (
                    f" AND pmod(xxhash64({chunk_column}), {buckets}) = {bucket}"
                    if buckets > 1
                    else ""
                )
                rows = (
                    self._spark_required()
                    .sql(f"SELECT {select} FROM {table} WHERE {where}{bucket_filter}")
                    .collect()
                )
                for row in rows:
                    payload: dict[str, Any] = {
                        "adm0_a3": str(row["adm0_a3"]),
                        "share": row["share"],
                        "is_dominant": row["is_dominant"],
                        "overlap_area_km2": row["overlap_area_km2"],
                    }
                    if kind == "polity_priogrid":
                        payload["gid"] = int(row["gid"])
                    else:
                        payload["h3_index"] = int(row["h3_index"])
                        payload["resolution"] = int(row["resolution"])
                    batch.append(payload)
                    if len(batch) >= self._edge_batch_size:
                        self._client.command(statement, {"rows": batch})
                        written += len(batch)
                        progress.update(len(batch))
                        batch = []
            if batch:
                self._client.command(statement, {"rows": batch})
                written += len(batch)
                progress.update(len(batch))
        return IngestResult(kind, written, resolution, unit="edges")

    def _require_polities(self) -> None:
        rows = self._client.query("MATCH (p:Polity) RETURN count(*) AS n").rows
        count = int(rows[0]["n"]) if rows else 0
        if count < 1:
            raise ValidationError(
                "No Polity vertices found. Run `vordb graph ingest polities` first.\n"
                "That command creates them from metadata.polities."
            )

    def _require_assignments(self, table: str, hint: str) -> None:
        if self._count(table, "is_dominant AND adm0_a3 IS NOT NULL", hint=hint) < 1:
            raise ValidationError(hint)

    def _collect(self, statement: str, hint: str) -> list[Any]:
        try:
            rows: list[Any] = list(self._spark_required().sql(statement).collect())
        except Exception as exc:
            if _missing_table(exc):
                raise ValidationError(hint) from exc
            raise
        else:
            return rows

    def _spark_required(self) -> SparkLike:
        if self._spark is None:
            raise ValidationError("This ingest needs Spark; connect the Spark session first")
        return self._spark

    def _count(self, table: str, where: str = "", *, hint: str = "") -> int:
        clause = f" WHERE {where}" if where else ""
        try:
            rows = (
                self._spark_required().sql(f"SELECT count(*) AS n FROM {table}{clause}").collect()
            )
        except Exception as exc:
            if _missing_table(exc):
                raise ValidationError(hint or f"{table} is unavailable") from exc
            raise
        return int(rows[0][0])


def _h3_buckets(total: int) -> int:
    """Return the number of H3 read buckets that fit under Spark's result cap."""
    return max(1, (total + _H3_CHUNK_ROWS - 1) // _H3_CHUNK_ROWS)


def _build_hint(kind: str, table: str, resolution: int | None = None) -> str:
    if kind == "polities":
        return (
            f"{table} has no rows. Build the source first:\n"
            "  vordb metadata download\n"
            "  vordb metadata upload ~/vordb/naturalearth/ne_10m_admin_0_countries "
            "--key naturalearth/ne_10m_admin_0_countries\n"
            "  vordb metadata build polities "
            "--manifest ~/vordb/naturalearth/provenance.json "
            "--source s3a://vordb/naturalearth/ne_10m_admin_0_countries/"
            "ne_10m_admin_0_countries.shp"
        )
    if kind == "priogrid":
        return f"{table} has no assignments. Build it first:\n  vordb metadata build priogrid"
    level = f" --resolution {resolution}" if resolution is not None else ""
    return f"{table} has no rows. Build it first:\n  vordb metadata build h3{level}"


def _missing_table(error: Exception) -> bool:
    text = str(error)
    return "TABLE_OR_VIEW_NOT_FOUND" in text or "Table or view not found" in text


def _polity_properties(row: Mapping[str, Any]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for column in _POLITY_INGEST_COLUMNS:
        value = row.get(column)
        if isinstance(value, str):
            value = value.strip()
            if value in _INVALID_TEXT:
                value = None
        if value is None:
            continue
        values["un_m49" if column == "un_a3" else column] = value
    return values


def _row_dict(row: Any) -> dict[str, Any]:
    if isinstance(row, Mapping):
        return dict(row)
    as_dict = getattr(row, "asDict", None)
    if callable(as_dict):
        return dict(as_dict(recursive=True))
    raise ValidationError("Spark returned a row without named columns")


def _chunks(values: list[dict[str, Any]], size: int) -> Iterator[list[dict[str, Any]]]:
    for start in range(0, len(values), size):
        yield values[start : start + size]


def _priogrid_batches(size: int) -> Iterator[list[dict[str, Any]]]:
    batch: list[dict[str, Any]] = []
    for gid in range(1, Priogrid.cell_count + 1):
        batch.append(Priogrid(gid).properties())
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch
