"""Object transfers through obstore, with a byte bar on every stream.

Every read and write goes through one library, so an ``https://`` source and an
``s3a://`` artifact share the same retry, multipart and progress behaviour.
The bar disables itself when stderr is not a terminal, which keeps tests, CI and
Spark logs clean.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlsplit

import obstore as obs
from obstore.store import ObjectStore, S3Store, from_url
from tqdm.auto import tqdm

from vordb.errors import ValidationError

CHUNK_SIZE = 5 * 1024 * 1024
"""Read and multipart chunk size; obstore's default."""

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
"""Browser user agent for public HTTP sources that reject library clients."""

__all__ = [
    "CHUNK_SIZE",
    "DEFAULT_USER_AGENT",
    "download",
    "put_file",
    "s3_store",
    "store_for",
]


def store_for(url: str, *, user_agent: str = DEFAULT_USER_AGENT) -> ObjectStore:
    """Return the store an ``s3://``, ``https://`` or ``memory://`` URL names.

    A path on the URL becomes the store prefix, so an empty object path reads
    the URL itself. HTTP stores send a browser user agent by default.
    """
    if urlsplit(url).scheme in {"http", "https"}:
        return from_url(url, client_options={"user_agent": user_agent})
    return from_url(url)


def s3_store(
    bucket: str,
    endpoint: str,
    credentials: tuple[str, str],
    *,
    region: str = "us-east-1",
) -> S3Store:
    """Return a path-style S3 store for one bucket and endpoint.

    ``allow_http`` is a client option, not an S3 config field, so an ``http``
    endpoint such as RustFS enables it explicitly.
    """
    access_key, secret_key = credentials
    scheme = urlsplit(endpoint).scheme or "http"
    return S3Store(
        bucket,
        endpoint=endpoint.rstrip("/"),
        region=region,
        access_key_id=access_key,
        secret_access_key=secret_key,
        virtual_hosted_style_request=False,
        client_options={"allow_http": scheme == "http"},
    )


def download(  # noqa: PLR0913 - one keyword per transfer control
    url: str,
    path: Path,
    *,
    store: ObjectStore | None = None,
    key: str = "",
    chunk_size: int = CHUNK_SIZE,
    user_agent: str = DEFAULT_USER_AGENT,
) -> int:
    """Stream ``url`` into ``path``, returning the number of bytes written.

    Args:
        url: Source URL, used to build a store when ``store`` is omitted.
        path: Destination file. Its parent directories are created.
        store: Pre-built store, for tests or a caller holding credentials.
        key: Object path inside ``store``. Empty reads the store prefix itself.
        chunk_size: Minimum chunk size handed to the progress bar.
        user_agent: Browser user agent sent to HTTP sources.

    Raises:
        ValidationError: The destination cannot be opened for writing.

    Returns:
        Number of bytes written.
    """
    source = store or store_for(url, user_agent=user_agent)
    response = obs.get(source, key)
    total = int(response.meta["size"])
    written = 0
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as handle, _bar(total, path.name) as bar:
            for block in response.stream(min_chunk_size=chunk_size):
                handle.write(block)
                written += len(block)
                bar.update(len(block))
    except OSError as exc:
        raise ValidationError(f"Cannot write {path}: {exc}") from exc
    return written


def put_file(
    store: ObjectStore,
    path: Path,
    key: str,
    *,
    chunk_size: int = CHUNK_SIZE,
) -> int:
    """Upload ``path`` to ``key``, returning the number of bytes sent.

    The file is streamed as multipart chunks, so peak memory stays at one chunk
    regardless of file size.

    Args:
        store: Destination store.
        path: Local file to read.
        key: Object path inside ``store``.
        chunk_size: Multipart chunk size.

    Raises:
        ValidationError: ``path`` is not a file.

    Returns:
        Number of bytes sent.
    """
    if not path.is_file():
        raise ValidationError(f"{path} is not a file")
    total = path.stat().st_size
    with _bar(total, path.name) as bar:
        obs.put(store, key, _blocks(path, chunk_size, bar), chunk_size=chunk_size)
    return total


def _blocks(path: Path, chunk_size: int, bar: tqdm) -> Iterator[bytes]:
    with path.open("rb") as handle:
        while block := handle.read(chunk_size):
            bar.update(len(block))
            yield block


def _bar(total: int, description: str) -> tqdm:
    return tqdm(
        total=total,
        desc=description,
        unit="B",
        unit_scale=True,
        unit_divisor=1024,
        disable=None,
    )
