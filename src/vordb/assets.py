"""A dataset release or object addressed by a bounding box.

``SpatialAsset`` is a catalog vertex, not one observation. It records where a
payload lives, what it covers, and when it was published. The spatial graph is
attached afterwards from the bounding box or exact geometry; the constructor
does not take a list of polities or cells.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, ClassVar

from vordb.data import Data, Governance, Provenance
from vordb.errors import ValidationError
from vordb.time import Time

__all__ = ["SpatialAsset"]

_BBOX_VALUES = 4
_LON_LIMIT = 180.0
_LAT_LIMIT = 90.0


class SpatialAsset(Data):
    """One payload with a bbox, provenance and an optional exact geometry."""

    dataset = "spatial_asset"
    identity_fields = ("asset_id",)
    label: ClassVar[str] = "SpatialAsset"

    def __init__(  # noqa: PLR0913 - one keyword per asset field
        self,
        *,
        asset_id: str,
        bbox: Sequence[float],
        data: Mapping[str, Any],
        time: Time | None = None,
        provenance: Provenance | None = None,
        governance: Governance | None = None,
    ) -> None:
        """Validate the asset key and bbox, then build the shared record.

        Args:
            asset_id: Stable identity, e.g. ``osm-de-2026-12-01``.
            bbox: ``(min_lon, min_lat, max_lon, max_lat)`` in WGS84.
            data: Payload metadata such as ``uri``, ``format``, ``sha256``.
            time: Optional publication or snapshot time.
            provenance: Optional source and comment.
            governance: Optional licence and access fields.

        Raises:
            ValidationError: The asset id is empty or the bbox is invalid.
        """
        key = asset_id.strip()
        if not key:
            raise ValidationError("asset_id must not be empty")
        min_lon, min_lat, max_lon, max_lat = _bbox(bbox)
        self.asset_id = key
        self.bbox = (min_lon, min_lat, max_lon, max_lat)
        payload = dict(data)
        payload.update(
            {
                "asset_id": key,
                "min_lon": min_lon,
                "min_lat": min_lat,
                "max_lon": max_lon,
                "max_lat": max_lat,
            }
        )
        geometry = payload.get("geometry")
        if geometry is not None and not isinstance(geometry, str):
            raise ValidationError("geometry must be WKT text")
        super().__init__(
            payload,
            space=None,
            time=time,
            provenance=provenance,
            governance=governance,
        )


def _bbox(value: Sequence[float]) -> tuple[float, float, float, float]:
    if len(value) != _BBOX_VALUES:
        raise ValidationError("bbox must have four values: min_lon, min_lat, max_lon, max_lat")
    try:
        min_lon, min_lat, max_lon, max_lat = (float(item) for item in value)
    except (TypeError, ValueError) as exc:
        raise ValidationError("bbox values must be numbers") from exc
    if not -_LON_LIMIT <= min_lon <= max_lon <= _LON_LIMIT:
        raise ValidationError(f"bbox longitude range is invalid: {min_lon}..{max_lon}")
    if not -_LAT_LIMIT <= min_lat <= max_lat <= _LAT_LIMIT:
        raise ValidationError(f"bbox latitude range is invalid: {min_lat}..{max_lat}")
    return min_lon, min_lat, max_lon, max_lat
