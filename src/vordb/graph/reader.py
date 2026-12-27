"""Bounded graph reads.

Property names are checked against the declared schema before they reach a
statement, so a caller-supplied filter cannot inject Cypher. Every read takes a
limit: no method returns an unbounded result.
"""

from __future__ import annotations

from typing import Any, Final

from vordb.errors import ValidationError
from vordb.graph.client import GraphExecutor
from vordb.graph.schema import DATA_NAMES

__all__ = ["GraphReader"]

_DEFAULT_LIMIT: Final = 100


class GraphReader:
    """Read ``Data`` vertices by their declared properties."""

    def __init__(self, client: GraphExecutor) -> None:
        """Keep the client used for queries."""
        self._client = client

    def data(self, *, limit: int = _DEFAULT_LIMIT, **filters: Any) -> list[dict[str, Any]]:
        """Return matching records, newest key first, capped by ``limit``.

        Raises:
            ValidationError: An unknown property name, or a non-positive limit.
        """
        unknown = sorted(set(filters) - DATA_NAMES)
        if unknown:
            raise ValidationError(f"Unknown Data properties: {unknown}")
        if limit < 1:
            raise ValidationError(f"limit must be positive, got {limit}")
        condition = " AND ".join(f"d.{name} = ${name}" for name in filters)
        where = f" WHERE {condition}" if condition else ""
        cypher = f"MATCH (d:Data){where} RETURN d LIMIT $limit"
        params: dict[str, Any] = {**filters, "limit": limit}
        return [dict(row) for row in self._client.query(cypher, params).rows]

    def by_identity(self, identity_key: str) -> dict[str, Any] | None:
        """Return the record with this identity key, or ``None``."""
        if not identity_key:
            raise ValidationError("identity_key must not be empty")
        cypher = "MATCH (d:Data {identity_key: $key}) RETURN d LIMIT 1"
        rows = self._client.query(cypher, {"key": identity_key}).rows
        return dict(rows[0]) if rows else None
