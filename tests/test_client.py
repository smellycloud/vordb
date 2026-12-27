"""Tests for the ArcadeDB HTTP client."""

from __future__ import annotations

import io
import json
import unittest
import urllib.error
from typing import Any
from unittest.mock import patch

from vordb.errors import ConnectionError, ValidationError
from vordb.graph.client import ArcadeDBClient

_URLOPEN = "vordb.graph.client.urllib.request.urlopen"


class FakeResponse:
    """Minimal stand-in for an ``http.client`` response."""

    def __init__(self, payload: dict[str, Any]) -> None:
        """Encode the payload the client will read."""
        self._body = json.dumps(payload).encode()

    def read(self) -> bytes:
        """Return the encoded body."""
        return self._body

    def __enter__(self) -> FakeResponse:
        """Enter the response context."""
        return self

    def __exit__(self, *exc_info: object) -> None:
        """Leave the response context."""


class BrokenResponse(FakeResponse):
    """A response whose body is not JSON."""

    def read(self) -> bytes:
        """Return bytes that are not JSON."""
        return b"not json"


def _capture(payload: dict[str, Any] | None = None) -> tuple[list[Any], Any]:
    """Return a request list and a urlopen replacement that records into it."""
    captured: list[Any] = []

    def fake_urlopen(request: Any, timeout: float | None = None) -> FakeResponse:
        _ = timeout
        captured.append(request)
        return FakeResponse(payload if payload is not None else {"result": []})

    return captured, fake_urlopen


def _http_error(code: int, payload: dict[str, Any]) -> urllib.error.HTTPError:
    body = io.BytesIO(json.dumps(payload).encode())
    return urllib.error.HTTPError("http://localhost", code, "boom", {}, body)  # type: ignore[arg-type]


def _client(**kwargs: Any) -> ArcadeDBClient:
    return ArcadeDBClient("http://localhost:2480", "vordb", **kwargs)


class ClientRoutingTest(unittest.TestCase):
    def test_routes_and_languages(self) -> None:
        cases = (
            ("query", "/api/v1/query/vordb", "cypher"),
            ("command", "/api/v1/command/vordb", "cypher"),
            ("sql", "/api/v1/command/vordb", "sql"),
        )

        for method, route, language in cases:
            with self.subTest(method=method):
                captured, fake = _capture()
                with patch(_URLOPEN, fake):
                    getattr(_client(), method)("RETURN 1")
                request = captured[0]
                self.assertTrue(request.full_url.endswith(route))
                self.assertEqual(json.loads(request.data)["language"], language)

    def test_queries_disable_the_default_row_cap(self) -> None:
        captured, fake = _capture()
        with patch(_URLOPEN, fake):
            _client().query("MATCH (d:Data) RETURN d")
        body = json.loads(captured[0].data)
        self.assertEqual(body["limit"], -1)

    def test_params_are_sent_only_when_present(self) -> None:
        cases: tuple[dict[str, Any] | None, ...] = ({"x": 1}, None)

        for params in cases:
            with self.subTest(params=params):
                captured, fake = _capture()
                with patch(_URLOPEN, fake):
                    _client().query("RETURN $x", params)
                body = json.loads(captured[0].data)
                self.assertEqual("params" in body, params is not None)


class ClientAuthTest(unittest.TestCase):
    def test_auth_header_follows_credentials(self) -> None:
        cases: tuple[tuple[tuple[str, str] | None, str | None], ...] = (
            (("alice", "secret"), "Basic YWxpY2U6c2VjcmV0"),
            (None, None),
        )

        for auth, expected in cases:
            with self.subTest(auth=auth):
                captured, fake = _capture()
                with patch(_URLOPEN, fake):
                    _client(auth=auth).query("RETURN 1")
                self.assertEqual(captured[0].get_header("Authorization"), expected)

    def test_empty_database_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            ArcadeDBClient("http://localhost:2480", "")


class ClientResultTest(unittest.TestCase):
    def test_rows_and_counters_are_parsed(self) -> None:
        payload = {"result": [{"a": 1}, "ignored"], "returned": 2, "truncated": True}
        _captured, fake = _capture(payload)

        with patch(_URLOPEN, fake):
            result = _client().query("RETURN 1")

        self.assertEqual(result.rows, ({"a": 1},))
        self.assertEqual(result.returned, 2)
        self.assertTrue(result.truncated)

    def test_missing_result_field_yields_no_rows(self) -> None:
        _captured, fake = _capture({})

        with patch(_URLOPEN, fake):
            result = _client().query("RETURN 1")

        self.assertEqual(result.rows, ())


class ClientErrorTest(unittest.TestCase):
    def _raise(self, error: BaseException) -> None:
        def fake_urlopen(request: Any, timeout: float | None = None) -> FakeResponse:
            _ = request, timeout
            raise error

        with patch(_URLOPEN, fake_urlopen):
            _client().query("RETURN 1")

    def test_server_detail_is_surfaced(self) -> None:
        with self.assertRaises(ConnectionError) as caught:
            self._raise(_http_error(500, {"detail": "Type not found"}))

        self.assertIn("Type not found", str(caught.exception))

    def test_unreachable_endpoint_is_reported(self) -> None:
        with self.assertRaises(ConnectionError) as caught:
            self._raise(urllib.error.URLError("connection refused"))

        self.assertIn("unreachable", str(caught.exception))

    def test_malformed_json_is_reported(self) -> None:
        def fake_urlopen(request: Any, timeout: float | None = None) -> BrokenResponse:
            _ = request, timeout
            return BrokenResponse({})

        with patch(_URLOPEN, fake_urlopen), self.assertRaises(ConnectionError):
            _client().query("RETURN 1")
