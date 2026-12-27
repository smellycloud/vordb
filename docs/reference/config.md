# `vordb.config`: settings persisted in `~/vordb/config.toml`

`Settings` holds the six non-secret deployment endpoints and names. Load it to
resolve ArcadeDB, Spark Connect, Iceberg catalog and RustFS defaults; save it
atomically with mode `0600`. The package reads no environment variables.

## Where it fits

You are here: `~/vordb/config.toml` → **`Settings.load()`** →
`Vordb.connect`, `MetadataIndex.connect`, `Uploader.from_settings`,
`spark_session` and the `vordb` CLI. See the
[package map](../overview.md#where-it-fits).

Callers: `runtime.Vordb.connect` (`url`, `database`), `auth._default_host`
(`url`), `metadata.upload.Uploader.from_settings` (`bucket`, `s3_endpoint`),
`metadata.commands` (`spark_connect`, `catalog`), `retrievers.base`
(`catalog`) and `cli` (`config`, setter commands). Tests:
[`tests/test_config.py`](../../tests/test_config.py) and
[`tests/test_cli.py`](../../tests/test_cli.py).

## Try it

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from vordb import Settings

with TemporaryDirectory() as tmp:
    path = Path(tmp) / "nested" / "config.toml"
    settings = Settings.load(path)
    updated = settings.updated(database="other")
    updated.save(path)
    print(Settings.load(path).database)
    print(oct(path.stat().st_mode & 0o777))
    try:
        settings.updated(unknown="x")
    except Exception as exc:
        print(type(exc).__name__, str(exc))
```

Expected output:

```text
other
0o600
ValidationError Unknown settings: ['unknown']
```

`Settings.load(path)` creates the parent directory and default file when
absent. `updated(unknown="x")` rejects the field before saving anything.

## Contract

```python
@dataclass(frozen=True, slots=True)
class Settings:
    url: str = "http://127.0.0.1:2480"
    database: str = "vordb"
    spark_connect: str = "sc://127.0.0.1:15002"
    catalog: str = "vordb"
    s3_endpoint: str = "http://127.0.0.1:9000"
    bucket: str = "vordb"
```

- `HOME_DIR = Path.home() / "vordb"`, `CONFIG_PATH = HOME_DIR / "config.toml"`.
- `Settings.default_path()` returns `CONFIG_PATH`.
- `Settings.load(path=None)` reads TOML from `path` or `CONFIG_PATH`. A missing
  file is created with defaults and returned. Unknown keys or non-string
  values raise `ValidationError`; a TOML parse error raises `ValidationError`
  naming the path.
- `Settings.save(path=None)` writes the six fields in stable order with JSON
  string escaping, creates the parent directory with mode `0700`, writes a
  temporary sibling, sets mode `0600`, then atomically replaces the target.
- `Settings.updated(**changes)` returns a frozen copy with changed fields;
  unknown field names raise `ValidationError`. It does not write disk.

The CLI maps commands to fields: `url`, `database`, `spark`,
`s3`, `bucket`, `catalog`; `vordb config` prints effective settings and the
path. Credentials never belong in this file; use [Auth](auth.md).

## What to avoid

- **Do not put passwords or tokens in `config.toml`.** Store credentials in
  `~/.netrc` with `vordb login`; `Settings` has no secret fields.
- **Do not read `os.environ` in package code.** The documented contract is
  config file plus netrc; environment overrides break reproducibility and are
  outside the settings loader.
- **Do not mutate `Settings` attributes.** It is a frozen dataclass; use
  `updated(...).save()` or `save()` explicitly.
- **Do not parse or edit the TOML with ad-hoc code.** Unknown keys are
  rejected on load by design; use the CLI setters or `Settings.updated()`.

## Extend or change it

- Add a non-secret setting by extending `_FIELD_NAMES`, the dataclass default,
  `cli._FIELD_BY_COMMAND` and `_SETTING_HELP`, then add round-trip and unknown-
  field tests in [`tests/test_config.py`](../../tests/test_config.py) and
  [`tests/test_cli.py`](../../tests/test_cli.py).
- Keep `save()` atomic and owner-only; tests assert the file mode. Changing
  field defaults affects every new user's first `Settings.load()`.
- Regression tests: [`tests/test_config.py`](../../tests/test_config.py) covers
  creation, round trip, owner-only mode and unknown keys;
  [`tests/test_cli.py`](../../tests/test_cli.py) covers CLI persistence and
  invalid config exits.

Next: store credentials for these endpoints in [Auth](auth.md) or open a
session with [Runtime](runtime.md).
