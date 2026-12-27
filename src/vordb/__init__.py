"""VORDB client and spatiotemporal library."""

from __future__ import annotations

from vordb.assets import SpatialAsset
from vordb.auth import credentials, login
from vordb.config import Settings
from vordb.data import Data, Governance, ImageData, Numeric, Provenance, SingleValue, Text
from vordb.errors import (
    AuthenticationError,
    ConnectionError,
    IngestError,
    ValidationError,
    VordbError,
)
from vordb.graph.asset_writer import AssetAnchor, AssetWriteCounts, AssetWriter
from vordb.graph.client import ArcadeDBClient, GraphExecutor, QueryResult
from vordb.graph.ingest import GraphIngester, IngestResult
from vordb.graph.reader import GraphReader
from vordb.graph.schema import SchemaManager
from vordb.graph.writer import GraphWriter, IngestReport
from vordb.metadata.index import MetadataIndex, default_index
from vordb.progress import spinner
from vordb.retrievers import BaseRetriever, MetadataRetriever
from vordb.runtime import Vordb, connect
from vordb.space import H3, Point, Polity, Priogrid, SpatialEntity, SpatialLookup
from vordb.time import Time

__version__ = "0.1.0"

__all__ = [
    "H3",
    "ArcadeDBClient",
    "AssetAnchor",
    "AssetWriteCounts",
    "AssetWriter",
    "AuthenticationError",
    "BaseRetriever",
    "ConnectionError",
    "Data",
    "Governance",
    "GraphExecutor",
    "GraphIngester",
    "GraphReader",
    "GraphWriter",
    # retrieval and metadata
    "ImageData",
    "IngestError",
    "IngestReport",
    "IngestResult",
    "MetadataIndex",
    "MetadataRetriever",
    "Numeric",
    "Point",
    "Polity",
    "Priogrid",
    "Provenance",
    "QueryResult",
    "SchemaManager",
    "Settings",
    # records and runtime
    "SingleValue",
    "SpatialAsset",
    "SpatialEntity",
    "SpatialLookup",
    "Text",
    "Time",
    "ValidationError",
    "Vordb",
    "VordbError",
    "__version__",
    "connect",
    "credentials",
    "default_index",
    "login",
    "spinner",
]
