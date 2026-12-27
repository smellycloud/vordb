# `vordb.metadata.upload`: `Uploader` and `s3a://` artifact URIs

`Uploader` copies local files into one bucket on one S3-compatible endpoint so
Spark Connect can read them as `s3a://` URIs. It resolves bucket, endpoint and
netrc credentials from settings, validates keys so they cannot escape the
bucket, and streams uploads through `vordb.storage.put_file`.

## Where it fits

You are here: local source cache/artifact → **`Uploader`** → RustFS
`s3a://<bucket>/<key>` → Spark shapefile view or `vordb-io` source read. See
the [package overview](../overview.md#where-it-fits) and
[metadata path](../architecture.md#metadata-path-and-iceberg-tables).

Callers: `metadata.commands.upload`, CLI `vordb metadata upload`, `vordb-io`
source downloaders/extractors (via `Uploader.from_settings`). Tests:
[`tests/test_upload.py`](../../tests/test_upload.py) and
[`tests/test_cli.py`](../../tests/test_cli.py).

## Try it

Offline with an injected `MemoryStore`:

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from obstore.store import MemoryStore
from vordb.metadata.upload import Uploader, s3_uri

store = MemoryStore()
with TemporaryDirectory() as tmp:
    path = Path(tmp) / "data.csv"
    path.write_text("a\n")
    uploader = Uploader("vordb", "http://127.0.0.1:9000", ("key", "secret"), store=store)
    uri = uploader.upload(path, "io/demo/data.csv")
    print(uri)
    print(bytes(store.get("io/demo/data.csv").bytes()))
print(s3_uri("vordb", "a/b"))
```

Expected output:

```text
s3a://vordb/io/demo/data.csv
b'a\n'
s3a://vordb/a/b
```

A live upload needs RustFS credentials in `~/.netrc` for the configured
`Settings.s3_endpoint` host; call shape:

```python
from pathlib import Path
from vordb.metadata.upload import Uploader

uploader = Uploader.from_settings()
uri = uploader.upload(Path("local.csv"), "io/demo/local.csv")
print(uri)
```

## Contract

### `s3_uri(bucket: str, key: str) -> str`

Returns `f"s3a://{bucket}/{key}"`. Empty bucket or key raises
`ValidationError`. It does no escaping or key normalization; `Uploader.upload`
validates keys before calling it.

### `Uploader(bucket, endpoint, credentials, *, region="us-east-1", store=None)`

- `bucket` must be non-empty (`ValidationError`); `endpoint` is stripped of
  trailing `/`; `credentials` is `(access_key, secret_key)` stored privately;
  `region` defaults `us-east-1`; optional `store` injects a pre-built
  `ObjectStore` for tests (otherwise the store is built on first use with
  `storage.s3_store(bucket, endpoint, credentials, region=region)`).
- `from_settings(settings=None) -> Uploader`: loads `Settings.load()` if no
  settings object is given and calls `auth.credentials(host_from_url(
  s3_endpoint))` for the S3 netrc entry, then constructs the uploader with
  `settings.bucket` and `settings.s3_endpoint`. Credential/host errors raise
  `AuthenticationError`/`ValidationError` from auth.
- `upload(path: Path, key: str) -> str`: validates `key` (non-empty, not
  starting `/`, no `..` path component) or raises `ValidationError`; calls
  `storage.put_file(self._s3(), path, key)` and returns `s3_uri(bucket, key)`.
  Missing/non-file path raises `ValidationError` from `put_file`. Re-uploading
  overwrites the object key atomically from obstore's perspective; there is no
  skip check.
- `upload_tree(directory: Path, prefix: str) -> list[str]`: requires an
  existing directory, walks sorted `rglob("*")` files ignoring AppleDouble
  names starting with `._`, uploads each with key `<prefix stripped>/<relative
  posix path>`, and returns URIs. Missing directory or no files (after ignoring
  `._`) raises `ValidationError` (`"<dir> is not a directory"` or `"<dir>
  holds no file"`); individual key errors propagate.

## What to avoid

- **Do not write to bucket-root-like keys or keys containing `..`.** Uploader
  rejects leading `/` and `..` path parts; use relative object keys such as
  `naturalearth/ne_10m_admin_0_countries` or `io/osm/de/file.pbf`.
- **Do not read Spark inputs from local vault paths when Spark Connect is
  remote.** Upload first and pass the returned `s3a://` URI; a local path only
  works when Spark shares the filesystem namespace.
- **Do not store S3 keys in config or environment.** `from_settings` reads
  them from `~/.netrc` for the S3 endpoint; run `vordb login <email>` (or
  `--host` for a distinct S3 key) to store them.
- **Do not upload AppleDouble `._*` files from external drives.** `upload_tree`
  skips them; a single-file `upload` does not inspect the name, so callers
  should avoid passing such files.
- **Do not add a second S3 client.** Use `storage.s3_store`/`put_file` so
  path-style HTTP and progress behavior remain consistent.

## Extend or change it

- To support another prefix rule, change `_check_key` and add rejection tests;
  keep the key validation at this trust boundary before any store call.
- For another bucket, construct a new `Uploader` with that bucket; there is no
  cross-bucket upload method, keep it one bucket per instance.
- Regression tests: [`tests/test_upload.py`](../../tests/test_upload.py) covers
  file copy, URI rejection, escaping key, missing file, empty bucket and tree
  upload/empty tree. [`tests/test_storage.py`](../../tests/test_storage.py)
  covers the underlying multipart/stream helpers.

Next: pass uploaded URIs to [Metadata build](metadata-build.md), or see the
CLI command in [Metadata commands](metadata-commands.md).
