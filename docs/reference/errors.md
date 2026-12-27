# `vordb.errors`: the exception hierarchy

All package-defined exceptions inherit from `VordbError`. Catch one of the
specific subclasses or `VordbError` at a CLI or script boundary; each
`VordbError` maps to a caller-actionable failure rather than an internal
stack-trace leak.

## Where it fits

You are here: invalid input, credentials, transport or ingest state →
**typed `VordbError`** → CLI prints `vordb: <message>` and exits 1, callers
branch on the subtype. See the [package map](../overview.md#where-it-fits).

Raised by every module: `ValidationError` in values, settings, schema and
metadata input; `AuthenticationError` in netrc handling; `ConnectionError` in
the ArcadeDB HTTP client and schema DDL; `IngestError` in graph property
encoding and ingest paths. Tests: [`tests/test_cli.py`](../../tests/test_cli.py),
[`tests/test_auth.py`](../../tests/test_auth.py),
[`tests/test_client.py`](../../tests/test_client.py),
[`tests/test_config.py`](../../tests/test_config.py).

## Try it

```python
from vordb.errors import AuthenticationError, ConnectionError, ValidationError, VordbError

try:
    raise ValidationError("bbox must have four values")
except VordbError as exc:
    print(type(exc).__name__)
    print(isinstance(exc, ValidationError))
    print(str(exc))

print(issubclass(AuthenticationError, VordbError))
print(issubclass(ConnectionError, VordbError))
```

Expected output:

```text
ValidationError
True
bbox must have four values
True
True
```

## Contract

| Class | Meaning | Typical trigger | Caller fix |
| --- | --- | --- | --- |
| `VordbError` | Base for all package errors | Catch-all at CLI boundary | Inspect message; catch subtype when branching |
| `ValidationError` | A record, setting, schema declaration, argument or DataFrame shape is invalid | Bad bbox, empty data, contradictory time, wrong identifier, non-positive limit, stale retriever schema, missing manifest field | Correct the input or rebuild the declared object |
| `AuthenticationError` | Credentials are missing, insecure or unusable | Missing `~/.netrc`, wrong owner, group/world-readable file, parse error, missing host entry, insecure write | Run `vordb login`; ensure mode `0600` and matching host |
| `ConnectionError` | A database, Spark or HTTP endpoint failed or could not be reached | ArcadeDB HTTP status (message includes status and server detail), unreachable host, dropped connection, malformed JSON, existing-property refusal that is not "already exists" | Check endpoint/service logs, retry after service is ready; schema ensure tolerates only "already exists" |
| `IngestError` | An ingest operation cannot store a value | Binary property (`bytes`) reaches the JSON graph writer | Encode bytes or add an explicit encoder; do not drop the value silently |

All are plain `Exception` subclasses with no custom `__init__`; construct with a
human-readable message. `ConnectionError` shadows the built-in name only inside
`vordb.errors`; import it explicitly as `from vordb import ConnectionError`
when needed.

## What to avoid

- **Do not catch only `Exception` and continue in CLI or ingest loops.** Branch
  on `ValidationError` for bad input, `AuthenticationError` for credential
  recovery, `ConnectionError` for retries and `IngestError` for rejected
  content.
- **Do not swallow `ConnectionError` from `SchemaManager.ensure()` unless the
  message says a property "already exists" or is a duplicate.** The schema
  manager already handles that narrow case so an existing property does not
  drop the HTTP connection; other connection failures must propagate.
- **Do not print secrets in error messages.** Auth errors name paths and hosts,
  never passwords or netrc contents.
- **Do not replace package errors with bare `ValueError` in public methods.**
  Callers and the CLI rely on `VordbError` for clean exit handling.

## Extend or change it

- Raise `ValidationError` from public validation code and preserve the original
  exception with `raise ... from exc` when wrapping parse/I/O failures, as
  `config._read`, `auth._parse` and `client._post` do.
- If adding a subclass, inherit from `VordbError` and update the CLI error
  mapping if it needs a different exit path. Add a test that the message
  identifies the offending value or file.
- Regression tests: [`tests/test_config.py`](../../tests/test_config.py),
  [`tests/test_auth.py`](../../tests/test_auth.py),
  [`tests/test_client.py`](../../tests/test_client.py) and
  [`tests/test_cli.py`](../../tests/test_cli.py).

Next: see where errors originate in [Config](config.md), [Auth](auth.md) or the
[Graph client](graph-client.md).
