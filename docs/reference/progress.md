# `vordb.progress`: elapsed-time spinner for blocking calls

`spinner()` is a context manager that shows a terminal elapsed-time bar only
after a short delay. It uses the terminal `tqdm` implementation so it can be
refreshed from a worker thread, and disables itself when stderr is not a TTY.

## Where it fits

You are here: blocking query or transfer → **`spinner(description)`** →
`Vordb.query` wraps every Cypher read so users see a quiet delay indicator.
See the [package map](../overview.md#where-it-fits).

Caller: `runtime.Vordb.query` wraps `self._client.query` with
`spinner("graph query")`. `vordb-io` uses `spinner` around graph queries and a
row bar for Spark conversions. Tests:
[`tests/test_progress.py`](../../tests/test_progress.py).

## Try it

```python
from vordb import spinner

with spinner("work", enabled=False):
    answer = 6 * 7
print(answer)
```

Expected output:

```text
42
```

With `enabled=True` (the default) on a terminal, a bar named `work` appears
after `delay=0.5` seconds and refreshes every `interval=0.1` seconds until the
block exits. In non-TTY output or tests it stays hidden.

## Contract

```python
@contextmanager
def spinner(
    description: str,
    *,
    enabled: bool = True,
    delay: float = 0.5,
    interval: float = 0.1,
) -> Iterator[None]
```

- Starts a daemon thread `vordb-spinner`; the thread waits `delay` seconds
  before creating `tqdm(desc=description, total=None, unit="",
  bar_format="{desc}: {elapsed}", disable=None, leave=False)`.
- On exit sets the stop event and joins the thread for up to 1 second.
- If `enabled` is false, `delay < 0` or `interval <= 0`, yields without
  starting a thread.
- The wrapped exception propagates unchanged; cleanup still runs in `finally`.
- No return value is yielded (`Iterator[None]`).

## What to avoid

- **Do not wrap fast in-memory operations in the default 0.5 s spinner.** It
  adds a thread that normally exits before drawing; reserve it for network or
  Spark calls that can stall.
- **Do not print from inside the context expecting ordered output.** The
  spinner owns the terminal line while active; let it close or disable it in
  non-interactive jobs.
- **Do not use `spinner` for measurable byte or row progress.** `storage` and
  `vordb-io` use `tqdm` byte/row bars where totals exist; `spinner` is for
  unknown-duration blocking calls.
- **Do not rely on spinner output in logs or tests.** `disable=None` hides it
  when output is not a terminal; assert behaviour, not terminal contents.

## Extend or change it

- Change timing defaults only with a measured slow-call use case; keep cleanup
  bounded by the 1-second thread join and preserve exception propagation.
- If a new blocking call needs a named indicator, call `with
  spinner("label"):`; do not add another threading helper.
- Regression tests: [`tests/test_progress.py`](../../tests/test_progress.py)
  checks disabled execution and tolerance of long calls.

Next: see its caller in [Runtime](runtime.md) or other progress patterns in
[Storage](storage.md).
