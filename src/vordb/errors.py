"""Exception hierarchy for VORDB."""

from __future__ import annotations


class VordbError(Exception):
    """Base class for every VORDB error."""


class ValidationError(VordbError):
    """A record, setting or schema declaration is invalid."""


class AuthenticationError(VordbError):
    """Credentials are missing, insecure or unusable."""


class IngestError(VordbError):
    """An ingest operation could not be completed."""


class ConnectionError(VordbError):
    """A database or compute endpoint could not be reached."""
