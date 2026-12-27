"""Common DataFrame retrieval: Spark session, catalog tables and time panels."""

# ruff: noqa: S608 - table names come from qualified identifiers.

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any, Protocol, cast

import pandera.pyspark as psa
from pandera.errors import SchemaError, SchemaErrors

from vordb.config import Settings
from vordb.errors import ValidationError
from vordb.metadata.tables import qualified
from vordb.time import Time

if TYPE_CHECKING:
    from pyspark.sql import DataFrame

__all__ = ["BaseRetriever", "SparkSessionLike"]


class SparkSessionLike(Protocol):
    """The Spark session operations a retriever needs."""

    def sql(self, statement: str) -> Any:
        """Run one SQL statement."""

    def createDataFrame(self, rows: Any, schema: Any = None) -> Any:
        """Build a DataFrame from local rows."""


class BaseRetriever:
    """Spark session, catalog table access and ``Time`` panels."""

    def __init__(
        self,
        spark: SparkSessionLike | None = None,
        *,
        catalog: str | None = None,
        validate: bool = True,
    ) -> None:
        """Bind a Spark session and Iceberg catalog, resolving defaults lazily."""
        if catalog is not None and not catalog:
            raise ValidationError("catalog must not be empty")
        self._spark = spark
        self._catalog = catalog
        self._validate = validate

    @property
    def spark(self) -> SparkSessionLike:
        """Return the injected session, or open the configured Spark Connect session."""
        if self._spark is None:
            commands = importlib.import_module("vordb.metadata.commands")
            self._spark = cast("SparkSessionLike", commands.spark_session())
        return self._spark

    @property
    def catalog(self) -> str:
        """Return the Iceberg catalog name."""
        if self._catalog is None:
            self._catalog = Settings.load().catalog
        return self._catalog

    def table(self, name: str) -> str:
        """Return a catalog-qualified table name."""
        return qualified(name, self.catalog)

    def sql(self, statement: str) -> DataFrame:
        """Run one SQL statement and return its DataFrame."""
        return cast("DataFrame", self.spark.sql(statement))

    def read(self, name: str) -> DataFrame:
        """Return every column of one table."""
        return self.sql(f"SELECT * FROM {self.table(name)}")

    @staticmethod
    def time_key(start: Time, end: Time) -> str:
        """Return the ``Time`` id column that keys a panel.

        Raises:
            ValidationError: The anchors use different precisions.
        """
        if not isinstance(start, Time) or not isinstance(end, Time):
            raise ValidationError("start and end must be Time instances")
        if start.precision != end.precision:
            raise ValidationError(
                f"start and end must use the same precision, got "
                f"{start.precision} and {end.precision}"
            )
        return f"{start.precision}_id"

    @classmethod
    def time_rows(cls, start: Time, end: Time) -> list[dict[str, Any]]:
        """Return one property row per ``Time`` in the inclusive range.

        Raises:
            ValidationError: The anchors use different precisions or the range
                is reversed.
        """
        key = cls.time_key(start, end)
        precision = start.precision
        if precision == "year":
            first = _required(start.year, "year")
            last = _required(end.year, "year")
            times = [Time(year=value) for value in range(first, last + 1)]
        elif precision == "month":
            first = _required(start.month_id, "month_id")
            last = _required(end.month_id, "month_id")
            times = [Time(month_id=value) for value in range(first, last + 1)]
        elif precision == "week":
            first = _required(start.week_id, "week_id")
            last = _required(end.week_id, "week_id")
            times = [Time(week_id=value) for value in range(first, last + 1)]
        else:
            first = _required(start.day_id, "day_id")
            last = _required(end.day_id, "day_id")
            times = [Time(day_id=value) for value in range(first, last + 1)]
        rows = [time.to_properties() for time in times]
        if not rows or key not in rows[0]:
            raise ValidationError(f"Time range does not produce {key}")
        return [dict(row) for row in rows]

    def time_panel(self, start: Time, end: Time) -> DataFrame:
        """Return a Spark DataFrame with one row per time key."""
        return cast("DataFrame", self.spark.createDataFrame(self.time_rows(start, end)))

    def with_time(self, frame: DataFrame, start: Time, end: Time) -> DataFrame:
        """Cross join a frame with the time panel."""
        return frame.crossJoin(self.time_panel(start, end))

    def checked(self, frame: DataFrame, schema: psa.DataFrameSchema) -> DataFrame:
        """Validate a frame against a Pandera schema, or return it disabled.

        Raises:
            ValidationError: The frame does not match the declared columns and types.
        """
        if not self._validate:
            return frame
        try:
            return schema.validate(frame, lazy=False)
        except (SchemaError, SchemaErrors) as exc:
            name = schema.name or "DataFrame"
            raise ValidationError(f"{name} does not match its schema: {exc}") from exc


def _required(value: int | None, name: str) -> int:
    if value is None:
        raise ValidationError(f"Time is missing {name}")
    return value
