"""Tests for the runtime entry point."""

from __future__ import annotations

import unittest
from typing import Any, cast
from unittest.mock import MagicMock, patch

from vordb.data import Numeric
from vordb.errors import AuthenticationError
from vordb.graph.client import GraphExecutor
from vordb.runtime import Vordb, connect
from vordb.space import Point


class Sample(Numeric):
    """A numeric record with a declared dataset."""

    dataset = "test_samples"


def _executor() -> Any:
    client = MagicMock()
    client.query.return_value.rows = ()
    return client


def _runtime(client: Any) -> Vordb:
    return Vordb(cast(GraphExecutor, client))


class ConnectTest(unittest.TestCase):
    def _settings(self) -> Any:
        settings = MagicMock()
        settings.url = "http://127.0.0.1:2480"
        settings.database = "vordb"
        return settings

    def test_connect_resolves_endpoint_and_credentials(self) -> None:
        with (
            patch("vordb.runtime.Settings.load", return_value=self._settings()),
            patch("vordb.runtime.credentials", return_value=("a@b.c", "pw")),
            patch("vordb.runtime.ArcadeDBClient") as client_class,
        ):
            runtime = connect()
            client_class.assert_called_once_with(
                "http://127.0.0.1:2480", "vordb", auth=("a@b.c", "pw"), timeout=30.0
            )

            client_class.reset_mock()
            connect(url="http://other:2480", database="other")
            client_class.assert_called_once_with(
                "http://other:2480", "other", auth=("a@b.c", "pw"), timeout=30.0
            )

        self.assertIsInstance(runtime, Vordb)

    def test_missing_credentials_propagate(self) -> None:
        with (
            patch("vordb.runtime.Settings.load", return_value=self._settings()),
            patch("vordb.runtime.credentials", side_effect=AuthenticationError("absent")),
            self.assertRaises(AuthenticationError),
        ):
            connect()


class DelegationTest(unittest.TestCase):
    def test_save_writes_through_the_client(self) -> None:
        client = _executor()

        action = _runtime(client).save(Sample(value=1.0, space=Point(0.0, 0.0)))

        self.assertEqual(action, "inserted")
        client.command.assert_called()

    def test_query_passes_params(self) -> None:
        client = _executor()

        _runtime(client).query("RETURN $x", {"x": 1})

        client.query.assert_called_with("RETURN $x", {"x": 1})

    def test_ensure_schema_runs_every_statement(self) -> None:
        client = _executor()

        count = _runtime(client).ensure_schema()

        self.assertGreater(count, 20)
        self.assertEqual(client.sql.call_count, count + 1)

    def test_close_releases_the_client(self) -> None:
        client = _executor()

        _runtime(client).close()

        client.close.assert_called_once()

    def test_context_manager_closes(self) -> None:
        client = _executor()

        with _runtime(client):
            pass

        client.close.assert_called_once()
