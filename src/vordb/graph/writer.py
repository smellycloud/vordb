"""Idempotent graph writes for ``Data`` records.

One record becomes one ``Data`` vertex, keyed by ``identity_key``:

- an unknown key inserts,
- a known key with the same ``hash_value`` skips,
- a known key with a different ``hash_value`` updates in place.

Space is written beside it: a ``Point`` (or ``Polity``) reached by ``where``,
the containing ``Priogrid`` and the seven ``H3Cell`` levels reached from the
point by ``located_in``. No time vertex is created.
"""

from __future__ import annotations

from collections.abc import Iterable, Sized
from dataclasses import dataclass, field
from typing import Any

from tqdm.auto import tqdm

from vordb.data import Data
from vordb.errors import IngestError, ValidationError
from vordb.graph.client import GraphExecutor
from vordb.graph.cypher import (
    LINK_POINT_H3,
    LINK_POINT_PRIOGRID,
    LINK_WHERE_POINT,
    LINK_WHERE_POLITY,
    UPSERT_DATA,
    UPSERT_H3,
    UPSERT_POINT,
    UPSERT_POLITY,
    UPSERT_PRIOGRID,
)
from vordb.hashing import canonical
from vordb.space import H3, H3_MAX_RESOLUTION, Polity, Priogrid

__all__ = ["GraphWriter", "IngestReport"]

_EXISTING = "MATCH (d:Data {identity_key: $key}) RETURN d.hash_value AS hash"


@dataclass
class IngestReport:
    """Outcome of a batch of records."""

    inserted: int = 0
    updated: int = 0
    skipped: int = 0
    rejected: int = 0
    errors: list[str] = field(default_factory=list)


class GraphWriter:
    """Write, update or skip records against one database."""

    def __init__(self, client: GraphExecutor) -> None:
        """Keep the client used for statements."""
        self._client = client

    def save(self, record: Data) -> str:
        """Write one record and return ``inserted``, ``updated`` or ``skipped``.

        Raises:
            IngestError: The record holds a value that cannot be stored yet.
        """
        properties = _properties(record)
        action = self._classify(record)
        if action == "skipped":
            return action
        self._client.command(UPSERT_DATA, {"key": record.identity_key, "props": properties})
        self._link_space(record)
        return action

    def save_many(self, records: Iterable[Data], *, progress: bool = True) -> IngestReport:
        """Write records one by one, recording per-record failures."""
        report = IngestReport()
        total = len(records) if isinstance(records, Sized) else None
        bar = tqdm(total=total, desc="Data", unit="record", disable=None) if progress else None
        try:
            for record in records:
                try:
                    action = self.save(record)
                except (ValidationError, IngestError) as exc:
                    report.rejected += 1
                    report.errors.append(str(exc))
                else:
                    setattr(report, action, getattr(report, action) + 1)
                if bar is not None:
                    bar.update(1)
        finally:
            if bar is not None:
                bar.close()
        return report

    def _classify(self, record: Data) -> str:
        existing = self._client.query(_EXISTING, {"key": record.identity_key})
        if not existing.rows:
            return "inserted"
        if existing.rows[0].get("hash") == record.hash_value:
            return "skipped"
        return "updated"

    def _link_space(self, record: Data) -> None:
        space = record.space
        if space is None:
            return
        if isinstance(space, Polity):
            self._client.command(UPSERT_POLITY, {"rows": [space.properties()]})
            self._client.command(
                LINK_WHERE_POLITY,
                {"key": record.identity_key, "adm0_a3": space.adm0_a3},
            )
            return
        lat, lon = record.stamps["lat"], record.stamps["lon"]
        self._client.command(UPSERT_POINT, {"lat": lat, "lon": lon})
        self._write_cells(record)
        self._client.command(
            LINK_WHERE_POINT,
            {"key": record.identity_key, "lat": lat, "lon": lon},
        )

    def _write_cells(self, record: Data) -> None:
        lat, lon = record.stamps["lat"], record.stamps["lon"]
        gid = int(record.stamps["priogrid_gid"])
        indexes = [
            int(record.stamps[f"h3_r{resolution:02d}"])
            for resolution in range(H3_MAX_RESOLUTION + 1)
        ]
        rows = [H3(index).properties() for index in indexes]
        self._client.command(UPSERT_PRIOGRID, {"rows": [Priogrid(gid).properties()]})
        self._client.command(UPSERT_H3, {"rows": rows})
        self._client.command(LINK_POINT_PRIOGRID, {"lat": lat, "lon": lon, "gid": gid})
        self._client.command(LINK_POINT_H3, {"lat": lat, "lon": lon, "indexes": indexes})


def _properties(record: Data) -> dict[str, Any]:
    values = record.to_properties()
    _reject_binary(values)
    normalized = canonical(values)
    if not isinstance(normalized, dict):
        raise IngestError("Record properties did not normalize to a mapping")
    return normalized


def _reject_binary(value: Any) -> None:
    if isinstance(value, bytes):
        raise IngestError("Binary values are not supported by the JSON writer yet")
    if isinstance(value, dict):
        for item in value.values():
            _reject_binary(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _reject_binary(item)
