"""ArcadeDB HTTP client.

Statements go through the documented HTTP API: ``POST /api/v1/query/{database}``
reads and ``POST /api/v1/command/{database}`` writes, with ``cypher`` or ``sql``
as the language. Authentication is HTTP Basic, built from the netrc credentials
the caller supplies.
"""

from __future__ import annotations

import base64
import http.client
import json
import urllib.error
import urllib.request
from collections.abc import Mapping
from functools import partialmethod
from typing import Any, Final, NamedTuple, Protocol

from vordb.context import ContextClosable
from vordb.errors import ConnectionError, ValidationError

_ENCODING: Final = "utf-8"
_NO_LIMIT: Final = -1

__all__ = ["ArcadeDBClient", "GraphExecutor", "QueryResult"]


class GraphExecutor(Protocol):
    """The statement surface the schema, writer and reader depend on."""

    def query(self, cypher: str, params: Mapping[str, Any] | None = None) -> QueryResult:
        """Run an openCypher read."""

    def command(self, cypher: str, params: Mapping[str, Any] | None = None) -> QueryResult:
        """Run an openCypher write."""

    def sql(self, statement: str, params: Mapping[str, Any] | None = None) -> QueryResult:
        """Run one SQL or DDL statement."""


class QueryResult(NamedTuple):
    """Rows returned by one statement."""

    rows: tuple[dict[str, Any], ...] = ()
    returned: int = 0
    truncated: bool = False


class ArcadeDBClient(ContextClosable):
    """A thin, synchronous client for one ArcadeDB database.

    ``query``, ``command`` and ``sql`` are the same call over the documented
    HTTP routes: ``/query`` with ``cypher``, ``/command`` with ``cypher``, and
    ``/command`` with ``sql``.
    """

    def __init__(
        self,
        base_url: str,
        database: str,
        *,
        auth: tuple[str, str] | None = None,
        timeout: float = 30.0,
    ) -> None:
        """Store the endpoint, database name and optional credentials."""
        if not database:
            raise ValidationError("database must not be empty")
        self.base_url = base_url.rstrip("/")
        self.database = database
        self.timeout = timeout
        self._auth = auth

    def close(self) -> None:
        """Release resources. The HTTP client keeps no connection pool."""

    def _execute(
        self,
        route: str,
        language: str,
        statement: str,
        params: Mapping[str, Any] | None = None,
    ) -> QueryResult:
        payload: dict[str, Any] = {
            "language": language,
            "command": statement,
            "limit": _NO_LIMIT,
        }
        if params:
            payload["params"] = dict(params)
        body = self._post(f"/api/v1/{route}/{self.database}", payload)
        result = body.get("result") or []
        rows = tuple(row for row in result if isinstance(row, dict))
        return QueryResult(
            rows=rows,
            returned=int(body.get("returned", len(rows))),
            truncated=bool(body.get("truncated", False)),
        )

    def _post(self, path: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        request = urllib.request.Request(  # noqa: S310 - scheme fixed by configuration
            f"{self.base_url}{path}",
            data=json.dumps(payload).encode(_ENCODING),
            headers=self._headers(),
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:  # noqa: S310
                decoded: dict[str, Any] = json.loads(response.read().decode(_ENCODING))
                return decoded
        except urllib.error.HTTPError as exc:
            raise ConnectionError(f"ArcadeDB {exc.code}: {_detail(exc)}") from exc
        except urllib.error.URLError as exc:
            raise ConnectionError(f"ArcadeDB unreachable at {self.base_url}: {exc.reason}") from exc
        except http.client.HTTPException as exc:
            raise ConnectionError(f"ArcadeDB closed the connection: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise ConnectionError("ArcadeDB returned malformed JSON") from exc

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self._auth is not None:
            user, password = self._auth
            token = base64.b64encode(f"{user}:{password}".encode(_ENCODING)).decode("ascii")
            headers["Authorization"] = f"Basic {token}"
        return headers

    query = partialmethod(_execute, "query", "cypher")
    command = partialmethod(_execute, "command", "cypher")
    sql = partialmethod(_execute, "command", "sql")


def _detail(error: urllib.error.HTTPError) -> str:
    try:
        payload = json.loads(error.read().decode(_ENCODING))
    except (OSError, json.JSONDecodeError):
        return str(error.reason)
    return str(payload.get("detail") or payload.get("error") or error.reason)
