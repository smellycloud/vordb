"""Upload an artifact to the bucket Spark reads through ``s3a://``.

RustFS credentials come from ``~/.netrc``, keyed by the S3 endpoint, so no secret
enters ``config.toml`` or the environment. Transfers go through obstore with a
byte bar and multipart concurrency.
"""

from __future__ import annotations

from pathlib import Path

from obstore.store import ObjectStore

from vordb import storage
from vordb.auth import credentials as netrc_credentials
from vordb.auth import host_from_url
from vordb.config import Settings
from vordb.errors import ValidationError

_DEFAULT_REGION = "us-east-1"

__all__ = ["Uploader", "s3_uri"]


def s3_uri(bucket: str, key: str) -> str:
    """Return the ``s3a://`` URI Spark reads for one artifact."""
    if not bucket or not key:
        raise ValidationError("bucket and key must not be empty")
    return f"s3a://{bucket}/{key}"


class Uploader:
    """Copy local files into one bucket on one S3 endpoint."""

    def __init__(
        self,
        bucket: str,
        endpoint: str,
        credentials: tuple[str, str],
        *,
        region: str = _DEFAULT_REGION,
        store: ObjectStore | None = None,
    ) -> None:
        """Keep the endpoint and credentials; build the store on first use."""
        if not bucket:
            raise ValidationError("bucket must not be empty")
        self.bucket = bucket
        self.endpoint = endpoint.rstrip("/")
        self._access_key, self._secret_key = credentials
        self._region = region
        self._store = store

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> Uploader:
        """Build an uploader from the config file and the S3 netrc entry."""
        resolved = settings or Settings.load()
        return cls(
            resolved.bucket,
            resolved.s3_endpoint,
            netrc_credentials(host_from_url(resolved.s3_endpoint)),
        )

    def upload(self, path: Path, key: str) -> str:
        """Copy ``path`` to ``key`` and return the ``s3a://`` URI.

        Raises:
            ValidationError: The key is empty or escapes the bucket.
        """
        _check_key(key)
        storage.put_file(self._s3(), path, key)
        return s3_uri(self.bucket, key)

    def upload_tree(self, directory: Path, prefix: str) -> list[str]:
        """Copy every file under ``directory`` to ``prefix``, preserving names.

        Raises:
            ValidationError: The directory is missing or holds no file.
        """
        if not directory.is_dir():
            raise ValidationError(f"{directory} is not a directory")
        root = prefix.strip("/")
        uris: list[str] = []
        for path in sorted(directory.rglob("*")):
            if path.is_file() and not path.name.startswith("._"):
                relative = path.relative_to(directory).as_posix()
                uris.append(self.upload(path, f"{root}/{relative}"))
        if not uris:
            raise ValidationError(f"{directory} holds no file")
        return uris

    def _s3(self) -> ObjectStore:
        if self._store is None:
            self._store = storage.s3_store(
                self.bucket,
                self.endpoint,
                (self._access_key, self._secret_key),
                region=self._region,
            )
        return self._store


def _check_key(key: str) -> None:
    if not key or key.startswith("/") or ".." in Path(key).parts:
        raise ValidationError(f"Invalid object key: {key!r}")
