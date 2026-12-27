"""Pandera schemas for the DataFrames returned by the retrievers."""

from __future__ import annotations

import json
from typing import Any, Final

import pandera.pyspark as psa
from pyspark.sql.types import ArrayType, BooleanType, StringType

__all__ = [
    "H3_CELLS_SCHEMA",
    "H3_PANEL_DOC_SCHEMA",
    "NEIGHBOURS_DOC_SCHEMA",
    "POLITIES_DOC_SCHEMA",
    "POLITIES_SCHEMA",
    "POLITIES_WITHOUT_NEIGHBOURS_SCHEMA",
    "POLITY_H3_DOC_SCHEMA",
    "POLITY_PRIOGRID_DOC_SCHEMA",
    "PRIOGRIDS_SCHEMA",
    "PRIOGRID_PANEL_DOC_SCHEMA",
    "UN_M49_SCHEMA",
    "neighbours_schema",
    "panel_schema",
    "polities_schema",
    "schema_doc",
]

_TIME_TYPES: dict[str, tuple[str, str]] = {
    "year_id": ("long", "Year id"),
    "month": ("long", "Month number, 1-12"),
    "month_id": ("long", "Month id from 1980"),
    "iso_week_year": ("long", "ISO week-numbering year"),
    "iso_week": ("long", "ISO week number, 1-53"),
    "week_id": ("long", "ISO week id from 1980"),
    "day": ("long", "Day of month"),
    "day_id": ("long", "Day id from 1980-01-01"),
}
_TIME_BY_PRECISION: dict[str, tuple[str, ...]] = {
    "year": ("year_id",),
    "month": ("year_id", "month", "month_id"),
    "week": ("year_id", "month", "month_id", "iso_week_year", "iso_week", "week_id"),
    "day": (
        "year_id",
        "month",
        "month_id",
        "iso_week_year",
        "iso_week",
        "week_id",
        "day",
        "day_id",
    ),
}


def _column(dtype: Any, description: str, *, nullable: bool = True) -> psa.Column:
    return psa.Column(dtype, nullable=nullable, description=description)


def _time_columns(precision: str, *, required: bool) -> dict[str, psa.Column]:
    names = _TIME_BY_PRECISION[precision]
    columns = {
        name: psa.Column(
            _TIME_TYPES[name][0],
            nullable=not required,
            required=required,
            description=_TIME_TYPES[name][1],
        )
        for name in names
    }
    columns["precision"] = psa.Column(
        "string",
        nullable=False,
        required=True,
        description="Time precision of the panel key",
    )
    return columns


def _all_time_columns() -> dict[str, psa.Column]:
    columns = {
        name: psa.Column(
            dtype,
            nullable=True,
            required=False,
            description=description,
        )
        for name, (dtype, description) in _TIME_TYPES.items()
    }
    columns["precision"] = psa.Column(
        "string",
        nullable=False,
        required=True,
        description="Time precision of the panel key",
    )
    return columns


_POLITY_COLUMN_SPEC = """
adm0_a3|string|Natural Earth adm0_a3 code|required
name|string|Short polity name
name_long|string|Long polity name
formal_en|string|Formal English name
sovereignt|string|Sovereign entity
type|string|Natural Earth feature type
iso_a2|string|Strict ISO 3166-1 alpha-2 code
iso_a2_eh|string|ISO alpha-2 with exceptional handling
iso_a3|string|Strict ISO 3166-1 alpha-3 code
iso_a3_eh|string|ISO alpha-3 with exceptional handling
iso_n3|string|ISO 3166-1 numeric code
iso_n3_eh|string|ISO numeric code with exceptional handling
un_a3|string|UN M49 numeric code
wb_a2|string|World Bank alpha-2 code
wb_a3|string|World Bank alpha-3 code
continent|string|Continent
region_un|string|UN region
subregion|string|UN subregion
region_wb|string|World Bank region
geometry_wkb|binary|Repaired polygon as WKB
bbox_min_lon|double|Bounding-box minimum longitude
bbox_min_lat|double|Bounding-box minimum latitude
bbox_max_lon|double|Bounding-box maximum longitude
bbox_max_lat|double|Bounding-box maximum latitude
area_km2|double|Geodesic area in square kilometres
source_version|string|Natural Earth release
source_checksum|string|Source archive SHA-256
"""


def _polity_columns() -> dict[str, psa.Column]:
    """Return every polity metadata column from the pipe-delimited spec."""
    columns: dict[str, psa.Column] = {}
    for line in _POLITY_COLUMN_SPEC.strip().splitlines():
        name, dtype, description, *flags = line.split("|")
        columns[name] = _column(dtype, description, nullable="required" not in flags)
    return columns


POLITIES_WITHOUT_NEIGHBOURS_SCHEMA = psa.DataFrameSchema(
    _polity_columns(),
    strict=True,
    name="polities",
    description="Polity metadata without the neighbour columns",
)
POLITIES_SCHEMA = psa.DataFrameSchema(
    {
        **_polity_columns(),
        "neighbours": _column(
            ArrayType(StringType(), False),
            "Neighbour adm0_a3 codes",
            nullable=False,
        ),
        "neighbour_count": _column("int", "Number of neighbouring polities", nullable=False),
    },
    strict=True,
    name="polities_with_neighbours",
    description="Polity metadata with neighbours",
)
POLITIES_DOC_SCHEMA = psa.DataFrameSchema(
    {
        **_polity_columns(),
        "neighbours": psa.Column(
            ArrayType(StringType(), False),  # type: ignore[arg-type]
            nullable=False,
            required=False,
            description="Neighbour adm0_a3 codes when with_neighbours=True",
        ),
        "neighbour_count": psa.Column(
            "int",
            nullable=False,
            required=False,
            description="Number of neighbouring polities when with_neighbours=True",
        ),
    },
    strict=True,
    name="polities_documentation",
    description="Polity metadata; neighbour columns depend on with_neighbours",
)

UN_M49_SCHEMA = psa.DataFrameSchema(
    {
        "global_code": _column("string", "Global M49 code"),
        "global_name": _column("string", "Global name"),
        "region_code": _column("string", "Region M49 code"),
        "region_name": _column("string", "Region name"),
        "subregion_code": _column("string", "Sub-region M49 code"),
        "subregion_name": _column("string", "Sub-region name"),
        "intermediate_region_code": _column("string", "Intermediate region M49 code"),
        "intermediate_region_name": _column("string", "Intermediate region name"),
        "country_name": _column("string", "Country or area name"),
        "m49_code": _column("string", "M49 numeric code", nullable=False),
        "iso_a2": _column("string", "ISO alpha-2 code"),
        "iso_a3": _column("string", "ISO alpha-3 code"),
        "ldc": _column("string", "Least Developed Country flag"),
        "lldc": _column("string", "Land Locked Developing Country flag"),
        "sids": _column("string", "Small Island Developing State flag"),
    },
    strict=True,
    name="un_m49",
    description="UN M49 country and area codes",
)

PRIOGRIDS_SCHEMA = psa.DataFrameSchema(
    {
        "gid": _column("long", "PRIO-GRID cell id", nullable=False),
        "row": _column("int", "One-based row from the south", nullable=False),
        "col": _column("int", "One-based column from the west", nullable=False),
        "resolution": _column("double", "Cell size in degrees", nullable=False),
        "centroid_lat": _column("double", "Cell centroid latitude", nullable=False),
        "centroid_lon": _column("double", "Cell centroid longitude", nullable=False),
        "geometry": _column("string", "Cell boundary as WKT", nullable=False),
    },
    strict=True,
    name="priogrids",
    description="Full PRIO-GRID domain",
)

H3_CELLS_SCHEMA = psa.DataFrameSchema(
    {
        "h3_index": _column("long", "H3 cell index", nullable=False),
        "resolution": _column("int", "H3 resolution", nullable=False),
    },
    strict=True,
    name="h3_cells",
    description="Full H3 domain for one resolution",
)

_PANEL_MEASURES: dict[str, psa.Column] = {
    "share": _column("double", "Polity area share"),
    "is_dominant": _column(BooleanType(), "Whether this polity dominates the cell"),
    "overlap_area_km2": _column("double", "Polity overlap area in square kilometres"),
    "dominance_score": _column("double", "Dominant share, or 1.0 for membership-only rows"),
}
_PRIOGRID_PANEL_BASE: dict[str, psa.Column] = {
    "gid": _column("long", "PRIO-GRID cell id", nullable=False),
    "centroid_lat": _column("double", "Cell centroid latitude", nullable=False),
    "centroid_lon": _column("double", "Cell centroid longitude", nullable=False),
    "resolution": _column("double", "Cell size in degrees", nullable=False),
    "adm0_a3": _column("string", "Dominant polity code"),
    **_PANEL_MEASURES,
}
_H3_PANEL_BASE: dict[str, psa.Column] = {
    "h3_index": _column("long", "H3 cell index", nullable=False),
    "resolution": _column("int", "H3 resolution", nullable=False),
    "adm0_a3": _column("string", "Dominant polity code"),
    **_PANEL_MEASURES,
}
_POLITY_PRIOGRID_BASE: dict[str, psa.Column] = {
    "adm0_a3": _column("string", "Polity code", nullable=False),
    "gid": _column("long", "PRIO-GRID cell id", nullable=False),
    **_PANEL_MEASURES,
}
_POLITY_H3_BASE: dict[str, psa.Column] = {
    "adm0_a3": _column("string", "Polity code", nullable=False),
    "h3_index": _column("long", "H3 cell index", nullable=False),
    "resolution": _column("int", "H3 resolution", nullable=False),
    **_PANEL_MEASURES,
}
_NEIGHBOUR_BASE: dict[str, psa.Column] = {
    "polity": _column("string", "Polity code", nullable=False),
    "neighbour": _column("string", "Neighbouring polity code", nullable=False),
    "shared_border_m": _column("double", "Shared border length in metres", nullable=False),
    "shared_border_km": _column("double", "Shared border length in kilometres", nullable=False),
    "source_version": _column("string", "Natural Earth release"),
    "source_checksum": _column("string", "Source archive SHA-256"),
}


def _panel_schema(
    base: dict[str, psa.Column],
    precision: str,
    *,
    name: str,
    description: str,
    documented: bool = False,
) -> psa.DataFrameSchema:
    columns = dict(base)
    columns.update(_all_time_columns() if documented else _time_columns(precision, required=True))
    return psa.DataFrameSchema(
        columns,
        strict=True,
        name=name,
        description=description,
    )


_PANEL_BASES: Final[dict[str, tuple[dict[str, psa.Column], str]]] = {
    "priogrid_polity_assignments": (
        _PRIOGRID_PANEL_BASE,
        "PRIO-GRID cells and their dominant polity by time key",
    ),
    "h3_polity_assignments": (_H3_PANEL_BASE, "H3 cells and their dominant polity by time key"),
    "polity_priogrids": (_POLITY_PRIOGRID_BASE, "One polity's dominant PRIO-GRID cells"),
    "polity_h3": (_POLITY_H3_BASE, "One polity's dominant H3 cells"),
}


def panel_schema(name: str, precision: str) -> psa.DataFrameSchema:
    """Return the panel schema for one result name and time precision."""
    base, description = _PANEL_BASES[name]
    return _panel_schema(base, precision, name=name, description=description)


def neighbours_schema(precision: str | None) -> psa.DataFrameSchema:
    """Return the neighbour schema, with or without time columns."""
    if precision is None:
        return psa.DataFrameSchema(
            _NEIGHBOUR_BASE,
            strict=True,
            name="polity_neighbours",
            description="Polity neighbour pairs",
        )
    return _panel_schema(
        _NEIGHBOUR_BASE,
        precision,
        name="polity_neighbours_panel",
        description="Polity neighbour pairs by time key",
    )


def polities_schema(*, with_neighbours: bool) -> psa.DataFrameSchema:
    """Return the polity schema for the selected neighbour option."""
    return POLITIES_SCHEMA if with_neighbours else POLITIES_WITHOUT_NEIGHBOURS_SCHEMA


_DOCUMENTED_SCHEMAS: Final[dict[str, psa.DataFrameSchema]] = {
    name: _panel_schema(
        base,
        "month",
        name=f"{name}_documentation",
        description=f"{description}; time columns depend on Time.precision",
        documented=True,
    )
    for name, (base, description) in _PANEL_BASES.items()
}
PRIOGRID_PANEL_DOC_SCHEMA = _DOCUMENTED_SCHEMAS["priogrid_polity_assignments"]
H3_PANEL_DOC_SCHEMA = _DOCUMENTED_SCHEMAS["h3_polity_assignments"]
POLITY_PRIOGRID_DOC_SCHEMA = _DOCUMENTED_SCHEMAS["polity_priogrids"]
POLITY_H3_DOC_SCHEMA = _DOCUMENTED_SCHEMAS["polity_h3"]
NEIGHBOURS_DOC_SCHEMA = _panel_schema(
    _NEIGHBOUR_BASE,
    "month",
    name="polity_neighbours_documentation",
    description="Neighbour pairs; time columns appear only with start/end",
    documented=True,
)


def _column_entries(columns: dict[str, Any]) -> list[str]:
    entries = []
    for name, spec in columns.items():
        nullable = "nullable" if spec.get("nullable", False) else "required"
        entries.append(f"`{name}` ({spec['dtype']}, {nullable}) {spec['description']}")
    return entries


def _wrap_entries(entries: list[str], *, per_line: int = 6) -> list[str]:
    return [
        "; ".join(entries[index : index + per_line]) + ";"
        for index in range(0, len(entries), per_line)
    ]


def schema_doc(schema: psa.DataFrameSchema) -> str:
    """Return a compact column summary for one Pandera schema."""
    columns = json.loads(schema.to_json())["columns"]
    time_names = set(_TIME_TYPES) | {"precision"}
    base = _wrap_entries(
        _column_entries({name: spec for name, spec in columns.items() if name not in time_names})
    )
    time = _wrap_entries(
        _column_entries({name: spec for name, spec in columns.items() if name in time_names})
    )
    lines = [f"Columns: {base[0]}", *base[1:]]
    if time:
        lines.extend(["", f"Time columns: {time[0]}", *time[1:]])
    return "\n".join(lines)
