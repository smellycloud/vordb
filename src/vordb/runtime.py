"""One entry point for schema, writes and reads.

``Vordb.connect()`` resolves the endpoint from ``~/vordb/config.toml`` and the
credentials from ``~/.netrc``, then exposes the four things a caller needs:
ensure the schema, save records, query the graph, and read through
``GraphReader``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from vordb.auth import credentials, host_from_url
from vordb.config import Settings
from vordb.context import ContextClosable
from vordb.data import Data
from vordb.graph.client import ArcadeDBClient, GraphExecutor, QueryResult
from vordb.graph.reader import GraphReader
from vordb.graph.schema import SchemaManager
from vordb.graph.writer import GraphWriter, IngestReport
from vordb.metadata.index import MetadataIndex, default_index
from vordb.progress import spinner

__all__ = ["Vordb", "connect"]


class Vordb(ContextClosable):
    """Schema, writer and reader bound to one database."""

    def __init__(self, client: GraphExecutor) -> None:
        """Bind the reader and writer to a statement executor."""
        self._client = client
        self.reader = GraphReader(client)
        self.writer = GraphWriter(client)

    @classmethod
    def connect(
        cls,
        *,
        url: str | None = None,
        database: str | None = None,
        timeout: float = 30.0,
    ) -> Vordb:
        """Open the configured database with credentials from ``~/.netrc``.

        Raises:
            AuthenticationError: No usable credential is stored for the host.
        """
        settings = Settings.load()
        endpoint = url or settings.url
        client = ArcadeDBClient(
            endpoint,
            database or settings.database,
            auth=credentials(host_from_url(endpoint)),
            timeout=timeout,
        )
        return cls(client)

    def ensure_schema(self) -> int:
        """Create missing types, properties and indexes; return the count."""
        return SchemaManager(self._client).ensure()

    @property
    def client(self) -> GraphExecutor:
        """Return the statement executor for advanced operations."""
        return self._client

    @property
    def index(self) -> MetadataIndex:
        """Return the process-wide Iceberg metadata index, opening it on first use."""
        return default_index()

    def save(self, record: Data) -> str:
        """Insert, update or skip one record."""
        return self.writer.save(record)

    def save_many(self, records: Iterable[Data]) -> IngestReport:
        """Save records one by one and return the outcome counts."""
        return self.writer.save_many(records)

    def query(self, cypher: str, params: Mapping[str, Any] | None = None) -> QueryResult:
        """Run an openCypher read, showing elapsed time while it waits."""
        with spinner("graph query"):
            return self._client.query(cypher, params)

    def close(self) -> None:
        """Release the underlying client when it owns resources."""
        closer = getattr(self._client, "close", None)
        if closer is not None:
            closer()


def connect(
    *,
    url: str | None = None,
    database: str | None = None,
    timeout: float = 30.0,
) -> Vordb:
    """Shortcut for :meth:`Vordb.connect`."""
    return Vordb.connect(url=url, database=database, timeout=timeout)
