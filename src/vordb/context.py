"""Shared ``with`` support for objects that own a connection."""

from __future__ import annotations

from typing import Self

__all__ = ["ContextClosable"]


class ContextClosable:
    """Return ``self`` on entry and run :meth:`close` on exit."""

    def close(self) -> None:
        """Release any held resources. Override when there is something to do."""

    def __enter__(self) -> Self:
        """Return this object for a ``with`` block."""
        return self

    def __exit__(self, *exc_info: object) -> None:
        """Close this object when the block ends."""
        self.close()
