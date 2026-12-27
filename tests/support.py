"""Shared Spark doubles for tests that never start a session."""

from __future__ import annotations

from typing import Any

__all__ = ["FakeFrame", "FakeSpark"]


class FakeFrame:
    """Answers ``collect`` with fixed rows."""

    def __init__(self, rows: list[list[Any]]) -> None:
        """Store the rows."""
        self._rows = rows

    def collect(self) -> list[list[Any]]:
        """Return the rows."""
        return self._rows


class _ViewFrame:
    """Accepts a temporary-view registration."""

    def createOrReplaceTempView(self, name: str) -> None:
        """Ignore the view name."""


class FakeSpark:
    """Records SQL and answers count queries."""

    def __init__(self, count: int = 10) -> None:
        """Start with a row count and an empty statement log."""
        self.count = count
        self.statements: list[str] = []

    def createDataFrame(self, rows: Any, schema: Any = None) -> Any:
        """Return a stand-in frame that ignores the registered view."""
        del rows, schema
        return _ViewFrame()

    def sql(self, statement: str) -> FakeFrame:
        """Record a statement, answering count queries with ``count``."""
        self.statements.append(statement)
        rows = [[self.count]] if statement.startswith("SELECT count(*)") else []
        return FakeFrame(rows)
