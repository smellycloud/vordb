# `vordb.storage`: stream HTTP and S3 objects through obstore

All object reads and writes go through `obstore` with one chunked streaming
path and a tqdm byte bar. HTTP stores send a browser user agent by default; S3
stores are path-style and explicitly allow HTTP endpoints such as RustFS.

## Where it fits

You are here: remote URL or local file → **`store_for` / `s3_store` /
`download` / `put_file`** → local file or object store → metadata downloads,
`Uploader` and Spark-readable RustFS artifacts. See the
[package map](../overview.md#where-it-fits).

Callers: `metadata.naturalearth` and `metadata.unm49` call `download`;
`metadata.upload.Uploader` builds a store with `s3_store` and uploads with
`put_file`; `vordb-io` uses the same helpers for source downloads/uploads.
Tests: [`tests/test_storage.py`](../../tests/test_storage.py); upload tests in
[`tests/test_upload.py`](../../tests/test_upload.py).

## Try it

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from obstore.store import MemoryStore
from vordb.storage import download, put_file, store_for

store = MemoryStore()
with TemporaryDirectory() as tmp:
    source = Path(tmp) / "payload.bin"
    source.write_bytes(b"abc")
    put_file(store, source, "nested/payload.bin", chunk_size=2)
    target = Path(tmp) / "copy.bin"
    written = download("memory://", target, store=store, key="nested/payload.bin", chunk_size=2)
    print(written, target.read_bytes())
print(type(store_for("memory://")).__name__)
```

Expected output:

```text
3 b'abc'
MemoryStore
```

The memory store example needs no network. In production, `store_for("https://...")`
returns an HTTP store, and `s3_store(...)` returns a RustFS/S3 store built from
netrc credentials.

## Contract

Constants: `CHUNK_SIZE = 5 * 1024 * 1024` (5 MiB, obstore default),
`DEFAULT_USER_AGENT` (Chrome-like browser string for public HTTP sources that
reject library clients).

### `store_for(url: str, *, user_agent: str = DEFAULT_USER_AGENT) -> ObjectStore`

Returns the `obstore.store.ObjectStore` named by an `http://`, `https://`,
`s3://` or `memory://` URL. Uses `from_url`; for HTTP/S sends
`client_options={"user_agent": user_agent}`. A path on the URL becomes the store
prefix, so an empty object key reads the URL itself. Unsupported or malformed
URLs raise the underlying obstore error.

### `s3_store(bucket, endpoint, credentials, *, region="us-east-1") -> S3Store`

Builds a path-style `S3Store` for one bucket and endpoint. `credentials` is
`(access_key, secret_key)`; `endpoint` is stripped of trailing `/`.
`virtual_hosted_style_request=False` and `client_options={"allow_http": True}`
only when the endpoint scheme is `http` (or omitted). Raises no custom error;
missing credentials surface when constructing the store.

### `download(url, path, *, store=None, key="", chunk_size=CHUNK_SIZE, user_agent=DEFAULT_USER_AGENT) -> int`

Streams `url` (or pre-built `store` at `key`) into `path`, returning bytes
written. Creates parent directories. Requires the source response to carry a
size metadata field (`Content-Length` for HTTP); a chunked response without it
fails before streaming. `OSError` while creating/writing the file becomes
`ValidationError` naming the path. The byte bar disables itself when stderr is
not a TTY.

### `put_file(store, path, key, *, chunk_size=CHUNK_SIZE) -> int`

Uploads one local file to `key` as multipart chunks, returning bytes sent.
Raises `ValidationError` when `path` is not a file. Reads and yields blocks of
`chunk_size`, so peak memory stays around one chunk regardless of file size.
The byte bar displays progress.

## What to avoid

- **Do not add a second HTTP or S3 client.** Every transfer must use these
  helpers so retries, chunking, user agent, path-style S3 and progress stay
  consistent; `vordb-io` and tests enforce this convention.
- **Do not pass `allow_http` in the S3 config dictionary.** obstore expects it
  in `client_options`, which `s3_store` sets; passing it elsewhere is ignored
  or rejected.
- **Do not promise streaming for a chunked HTTP response without
  `Content-Length`.** `download` reads `response.meta["size"]` before the first
  chunk; check the source with `curl -sI` first.
- **Do not treat local cache as the source of truth in ingest.** Upload raw
  artifacts to RustFS through `Uploader` before Spark reads them; local files
  are resume/cache state.
- **Do not call `download` on an unbounded public URL in tests.** Inject a
  `MemoryStore` or `fetch` callable instead.

## Extend or change it

- To support another transfer backend, add a documented scheme to `store_for`
  only if obstore supports it; do not wrap another client. Keep `put_file` and
  `download` as the shared paths.
- If adding auth or region options, thread them through `s3_store` and
  `Uploader`, with tests asserting `client_options` and `config` in
  [`tests/test_storage.py`](../../tests/test_storage.py).
- Regression tests: [`tests/test_storage.py`](../../tests/test_storage.py)
  covers scheme dispatch, browser user agent, path-style HTTP S3, chunked
  download/upload and missing file rejection.

Next: see artifact upload and Spark URIs in [Metadata upload](metadata-upload.md)
or source download manifests in [Metadata sources](metadata-sources.md).
