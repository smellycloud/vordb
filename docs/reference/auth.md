# `vordb.auth`: credentials from `~/.netrc`

Store one login for every configured endpoint with `vordb login`; read it back
by `host:port` with `credentials()`. Credentials never enter `config.toml` or
environment variables. The netrc file must be owned by the current user and
must not be group- or world-readable.

## Where it fits

You are here: login prompt or `vordb login` → **`~/.netrc`** →
`Vordb.connect` (ArcadeDB Basic auth) and `Uploader.from_settings` (RustFS S3).
See the [package map](../overview.md#where-it-fits).

Callers: `runtime.Vordb.connect` calls `credentials(host_from_url(endpoint))`;
`metadata.upload.Uploader.from_settings` calls `credentials` for the S3
endpoint; `cli.main` calls `login_hosts` for the configured ArcadeDB URL and
S3 endpoint (or a `--host` override). Tests:
[`tests/test_auth.py`](../../tests/test_auth.py) and
[`tests/test_cli.py`](../../tests/test_cli.py#L61).

## Try it

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from vordb.auth import credentials, host_from_url, login

with TemporaryDirectory() as tmp:
    netrc = Path(tmp) / "netrc"
    stored = login("you@example.org", password="secret", host="127.0.0.1:2480", netrc_path=netrc)
    print(stored, host_from_url("http://127.0.0.1:2480/api/v1/databases"))
    print(credentials("127.0.0.1:2480", netrc_path=netrc))
    print(oct(netrc.stat().st_mode & 0o777))
```

Expected output:

```text
127.0.0.1:2480 127.0.0.1:2480
('you@example.org', 'secret')
0o600
```

The example uses a temporary netrc path; normal callers omit `netrc_path` to
use `NETRC_PATH` (`~/.netrc`). It writes a real credential file, so never point
tests at your real home netrc.

## Contract

Constants: `NETRC_PATH = Path.home() / ".netrc"`, `Auth = tuple[str | None,
str | None, str | None]` (login, account, password).

### `host_from_url(url: str) -> str`

Returns the URL netloc (`host:port`) as the netrc machine name. Accepts a full
URL or a bare netloc like `127.0.0.1:2480` (prepends `//` for parsing). Empty
or hostless input raises `ValidationError`.

### `login(email, *, password=None, host=None, netrc_path=None, prompt=None) -> str`

Stores one credential and returns the stored machine name. `host` defaults to
the ArcadeDB URL host from `Settings.load().url`. `password` is prompted with
`getpass.getpass` (or `prompt`) when omitted; an empty password raises
`ValidationError`. Delegates to `login_hosts` with one host.

### `login_hosts(email, hosts, *, password=None, netrc_path=None, prompt=None) -> list[str]`

Stores the same login/password for every unique host, reading the password
once, and returns the machine names in first-seen order. `email` and every host
must be non-empty and contain no whitespace or `#`; otherwise
`ValidationError`. An empty host list or empty password raises
`ValidationError`. The file is rewritten whole: existing other machines,
`default` entry and `macdef` blocks survive, comments do not. Writes use a
temporary sibling with mode `0600` and atomic replace; failure to write raises
`OSError` unless wrapped by callers (see `AuthenticationError` contract).

### `credentials(host=None, *, netrc_path=None) -> tuple[str, str]`

Returns `(login, password)` for `host` (default: configured ArcadeDB host).
Looks up the `host:port` machine first; if absent and the host contains `:`,
falls back to the bare hostname. Raises `AuthenticationError` when the file is
missing, owned by another user, readable by group/others, unparsable, or has
no complete login/password entry for the host. The message names the machine
and says to run `vordb login`.

## What to avoid

- **Do not print, commit or paste `~/.netrc`.** Error messages never include
  passwords; keep it out of logs and repositories.
- **Do not create the netrc with default umask permissions.** `login` writes
  mode `0600` and `credentials` refuses group/other-readable files. Fix with
  `chmod 600 ~/.netrc`.
- **Do not expect comments to survive a login rewrite.** `netrc` can parse but
  not save, so `_write` re-renders machines and macros; comments are dropped.
- **Do not pass whitespace or `#` in email, host or password.** Tokens are
  validated before writing to keep the netrc render unambiguous.
- **Do not use a bare hostname when a port-specific entry exists.** Lookup
  prefers `host:port` and falls back to hostname only when absent.

## Extend or change it

- For another endpoint, pass its `host:port` to `login_hosts` or use
  `vordb login email --host host:port`; keep credentials out of settings.
- If adding a new credential consumer, call `credentials(host_from_url(url))`
  and let `AuthenticationError` reach the caller; do not add environment
  fallbacks.
- Regression tests: [`tests/test_auth.py`](../../tests/test_auth.py) covers
  URL parsing, round trip, owner-only mode, multi-host login, prompting,
  preserved other machines, re-login replacement, bare-host fallback and
  missing/insecure/unknown-host errors.

Next: use the stored login in [Runtime](runtime.md) or [Metadata upload](metadata-upload.md).
