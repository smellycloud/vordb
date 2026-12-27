"""Write :class:`SpatialAsset` vertices and their ``located_in`` anchors."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal

from vordb.assets import SpatialAsset
from vordb.errors import IngestError, ValidationError
from vordb.graph.client import GraphExecutor
from vordb.graph.cypher import (
    DELETE_ASSET_EDGES,
    LINK_ASSET_H3,
    LINK_ASSET_POLITY,
    LINK_ASSET_PRIOGRID,
    UPSERT_H3,
    UPSERT_POLITY,
    UPSERT_PRIOGRID,
    UPSERT_SPATIAL_ASSET,
)
from vordb.hashing import canonical, payload_hash
from vordb.space import H3, H3_MAX_RESOLUTION, Priogrid

__all__ = ["AssetAnchor", "AssetWriteCounts", "AssetWriter"]

logger = logging.getLogger(__name__)

AnchorKind = Literal["polity", "priogrid", "h3"]

_LOOKUP: Final = (
    "MATCH (a:SpatialAsset) WHERE a.identity_key IN $keys "
    "RETURN a.identity_key AS key, a.hash_value AS hash, a.anchor_hash AS anchor_hash"
)


@dataclass(frozen=True, slots=True)
class AssetAnchor:
    """One polity, PRIO-GRID or H3 anchor for an asset."""

    kind: AnchorKind
    key: str | int
    share: float = 1.0
    is_dominant: bool = False
    overlap_area_km2: float | None = None
    resolution: int | None = None
    match: str = "geometry"
    approximate: bool = False

    def __post_init__(self) -> None:
        """Validate the anchor kind, key and edge fields."""
        if self.kind not in {"polity", "priogrid", "h3"}:
            raise ValidationError(f"Unknown anchor kind: {self.kind!r}")
        if not 0.0 <= float(self.share) <= 1.0:
            raise ValidationError(f"share must be 0..1, got {self.share}")
        if self.kind == "h3":
            if self.resolution is None:
                raise ValidationError("H3 anchors need a resolution")
            if not 0 <= int(self.resolution) <= H3_MAX_RESOLUTION:
                raise ValidationError(f"H3 resolution must be 0-6, got {self.resolution}")
        elif self.resolution is not None:
            raise ValidationError("resolution is only valid for H3 anchors")
        if self.match not in {"bbox", "geometry"}:
            raise ValidationError(f"match must be 'bbox' or 'geometry', got {self.match!r}")


@dataclass(slots=True)
class AssetWriteCounts:
    """Outcome counters for one asset batch."""

    inserted: int = 0
    updated: int = 0
    skipped: int = 0
    failed: int = 0
    anchors: int = 0

    def add(self, other: AssetWriteCounts) -> None:
        """Merge another batch's counters into this one."""
        self.inserted += other.inserted
        self.updated += other.updated
        self.skipped += other.skipped
        self.failed += other.failed
        self.anchors += other.anchors


class AssetWriter:
    """Write assets by identity and replace their anchors when they change."""

    def __init__(self, client: GraphExecutor, *, batch_size: int = 5_000) -> None:
        """Keep the client and validate the anchor batch size."""
        if batch_size < 1:
            raise ValidationError(f"batch_size must be positive, got {batch_size}")
        self._client = client
        self._batch_size = batch_size

    def save_many(
        self,
        assets: Iterable[tuple[SpatialAsset, Sequence[AssetAnchor]]],
    ) -> AssetWriteCounts:
        """Write asset/anchor pairs, returning the summed outcome."""
        counts = AssetWriteCounts()
        batch: list[tuple[SpatialAsset, Sequence[AssetAnchor]]] = []
        for item in assets:
            batch.append(item)
            if len(batch) >= self._batch_size:
                counts.add(self.save_batch(batch))
                batch = []
        if batch:
            counts.add(self.save_batch(batch))
        return counts

    def save_batch(
        self,
        batch: Sequence[tuple[SpatialAsset, Sequence[AssetAnchor]]],
    ) -> AssetWriteCounts:
        """Classify, upsert and relink one asset batch."""
        if not batch:
            return AssetWriteCounts()
        keys = [asset.identity_key for asset, _ in batch]
        if len(keys) != len(set(keys)):
            raise ValidationError("A batch contains duplicate asset identity keys")
        existing = self._lookup(keys)
        prepared: list[tuple[SpatialAsset, tuple[AssetAnchor, ...], str]] = []
        skipped = 0
        for asset, anchors in batch:
            unique = _dedupe(anchors)
            anchor_hash = _anchor_hash(unique)
            found = existing.get(asset.identity_key)
            content_changed = found is None or found[0] != asset.hash_value
            anchors_changed = found is None or found[1] != anchor_hash
            if not content_changed and not anchors_changed:
                skipped += 1
                continue
            prepared.append((asset, unique, anchor_hash))
        if not prepared:
            return AssetWriteCounts(skipped=skipped)
        self._delete_edges([asset.identity_key for asset, _, _ in prepared])
        self._upsert_assets(prepared)
        anchor_count = self._link_anchors(prepared)
        inserted = sum(1 for asset, _, _ in prepared if asset.identity_key not in existing)
        updated = len(prepared) - inserted
        logger.info(
            "SpatialAsset batch: inserted=%d updated=%d skipped=%d anchors=%d",
            inserted,
            updated,
            skipped,
            anchor_count,
        )
        return AssetWriteCounts(
            inserted=inserted,
            updated=updated,
            skipped=skipped,
            anchors=anchor_count,
        )

    def _lookup(self, keys: Sequence[str]) -> dict[str, tuple[str, str]]:
        result: dict[str, tuple[str, str]] = {}
        for chunk in _chunks(keys, self._batch_size):
            rows = self._client.query(_LOOKUP, {"keys": list(chunk)}).rows
            for row in rows:
                result[str(row["key"])] = (
                    str(row["hash"]),
                    str(row.get("anchor_hash") or ""),
                )
        return result

    def _delete_edges(self, keys: Sequence[str]) -> None:
        for chunk in _chunks(keys, self._batch_size):
            self._client.command(DELETE_ASSET_EDGES, {"keys": list(chunk)})

    def _upsert_assets(
        self,
        prepared: Sequence[tuple[SpatialAsset, tuple[AssetAnchor, ...], str]],
    ) -> None:
        rows = [
            _properties(asset, anchors, anchor_hash) for asset, anchors, anchor_hash in prepared
        ]
        for chunk in _chunks(rows, self._batch_size):
            self._client.command(UPSERT_SPATIAL_ASSET, {"rows": list(chunk)})

    def _link_anchors(
        self,
        prepared: Sequence[tuple[SpatialAsset, tuple[AssetAnchor, ...], str]],
    ) -> int:
        polities: list[dict[str, str]] = []
        priogrids: list[dict[str, Any]] = []
        h3: list[dict[str, Any]] = []
        links: dict[str, list[dict[str, Any]]] = {"polity": [], "priogrid": [], "h3": []}
        for asset, anchors, _ in prepared:
            for anchor in anchors:
                if anchor.kind == "polity":
                    polities.append({"adm0_a3": str(anchor.key)})
                elif anchor.kind == "priogrid":
                    gid = int(anchor.key)
                    priogrids.append(
                        {
                            "gid": gid,
                            "row": Priogrid(gid).row,
                            "col": Priogrid(gid).col,
                            "resolution": 0.5,
                        }
                    )
                else:
                    h3.append(
                        {
                            "h3_index": int(anchor.key),
                            "resolution": int(anchor.resolution or H3(int(anchor.key)).resolution),
                        }
                    )
                links[anchor.kind].append(
                    {
                        "asset_key": asset.identity_key,
                        "key": anchor.key,
                        "share": float(anchor.share),
                        "is_dominant": bool(anchor.is_dominant),
                        "overlap_area_km2": anchor.overlap_area_km2,
                        "resolution": anchor.resolution,
                        "match": anchor.match,
                        "approximate": bool(anchor.approximate),
                    }
                )
        self._upsert_vertices(UPSERT_POLITY, polities)
        self._upsert_vertices(UPSERT_PRIOGRID, priogrids)
        self._upsert_vertices(UPSERT_H3, h3)
        total = 0
        for kind, statement in (
            ("polity", LINK_ASSET_POLITY),
            ("priogrid", LINK_ASSET_PRIOGRID),
            ("h3", LINK_ASSET_H3),
        ):
            rows = links[kind]
            for chunk in _chunks(rows, self._batch_size):
                self._client.command(statement, {"rows": list(chunk)})
            total += len(rows)
        return total

    def _upsert_vertices(self, statement: str, rows: Sequence[Mapping[str, Any]]) -> None:
        if not rows:
            return
        seen: dict[Any, Mapping[str, Any]] = {}
        for row in rows:
            key = row.get("h3_index", row.get("gid", row.get("adm0_a3")))
            seen[key] = row
        for chunk in _chunks(list(seen.values()), self._batch_size):
            self._client.command(statement, {"rows": [dict(row) for row in chunk]})


def _dedupe(anchors: Sequence[AssetAnchor]) -> tuple[AssetAnchor, ...]:
    kept: dict[tuple[str, str | int], AssetAnchor] = {}
    for anchor in anchors:
        key = (anchor.kind, anchor.key)
        current = kept.get(key)
        if current is None or anchor.share > current.share:
            kept[key] = anchor
    return tuple(
        sorted(
            kept.values(),
            key=lambda item: (item.kind, str(item.key), item.resolution or -1),
        )
    )


def _anchor_hash(anchors: Sequence[AssetAnchor]) -> str:
    payload = [
        {
            "kind": anchor.kind,
            "key": anchor.key,
            "share": anchor.share,
            "is_dominant": anchor.is_dominant,
            "overlap_area_km2": anchor.overlap_area_km2,
            "resolution": anchor.resolution,
            "match": anchor.match,
            "approximate": anchor.approximate,
        }
        for anchor in anchors
    ]
    return payload_hash({"anchors": payload})


def _properties(
    asset: SpatialAsset,
    anchors: Sequence[AssetAnchor],
    anchor_hash: str,
) -> dict[str, Any]:
    values = canonical(asset.to_properties())
    if not isinstance(values, Mapping):
        raise IngestError("Asset properties did not normalize to a mapping")
    resolved = dict(values)
    resolved["anchor_hash"] = anchor_hash
    resolved["anchor_count"] = len(anchors)
    resolutions = [
        int(anchor.resolution)
        for anchor in anchors
        if anchor.kind == "h3" and anchor.resolution is not None
    ]
    resolved["max_resolution"] = max(resolutions) if resolutions else None
    _reject_binary(resolved)
    return resolved


def _reject_binary(value: Any) -> None:
    if isinstance(value, bytes):
        raise IngestError("Binary values need an explicit encoder")
    if isinstance(value, Mapping):
        for item in value.values():
            _reject_binary(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _reject_binary(item)


def _chunks(values: Sequence[Any], size: int) -> Iterable[Sequence[Any]]:
    for start in range(0, len(values), size):
        yield values[start : start + size]
