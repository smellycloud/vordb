"""Elapsed-time feedback for blocking graph and storage calls."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager

from tqdm.std import tqdm

__all__ = ["spinner"]


@contextmanager
def spinner(
    description: str,
    *,
    enabled: bool = True,
    delay: float = 0.5,
    interval: float = 0.1,
) -> Iterator[None]:
    """Show an elapsed-time spinner while a blocking call runs.

    The bar appears only after ``delay`` seconds, so fast queries stay quiet.
    It uses the terminal ``tqdm`` implementation, which also works when the
    spinner is refreshed from its worker thread. ``tqdm`` disables itself when
    the output is not a terminal.

    Args:
        description: Short label shown before the elapsed time.
        enabled: Set false to skip the thread entirely.
        delay: Seconds to wait before showing the bar.
        interval: Seconds between refreshes.

    Yields:
        Nothing; the wrapped call runs in the context.
    """
    if not enabled or delay < 0 or interval <= 0:
        yield
        return

    stop = threading.Event()

    def tick() -> None:
        if stop.wait(delay):
            return
        bar = tqdm(
            desc=description,
            total=None,
            unit="",
            bar_format="{desc}: {elapsed}",
            disable=None,
            leave=False,
        )
        try:
            while not stop.wait(interval):
                bar.refresh()
        finally:
            bar.close()

    thread = threading.Thread(target=tick, name="vordb-spinner", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=1.0)
