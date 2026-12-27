"""Tests for netrc credentials."""

from __future__ import annotations

import stat
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from vordb.auth import credentials, host_from_url, login, login_hosts
from vordb.errors import AuthenticationError, ValidationError

_VALUE = "s3cret"
_HOST = "127.0.0.1:2480"


class HostTest(unittest.TestCase):
    def test_host_is_the_netloc(self) -> None:
        self.assertEqual(host_from_url("http://127.0.0.1:2480"), _HOST)

    def test_bare_netloc_is_accepted(self) -> None:
        self.assertEqual(host_from_url(_HOST), _HOST)

    def test_url_without_host_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            host_from_url("http://")


class NetrcCase(unittest.TestCase):
    path: Path

    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / ".netrc"

    def store(self, email: str = "a@b.c", host: str = _HOST, value: str = _VALUE) -> None:
        login(email, password=value, host=host, netrc_path=self.path)


class LoginTest(NetrcCase):
    def test_round_trip(self) -> None:
        self.store()

        self.assertEqual(credentials(_HOST, netrc_path=self.path), ("a@b.c", _VALUE))

    def test_file_is_owner_only(self) -> None:
        self.store()

        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    def test_login_hosts_stores_one_password_for_every_endpoint(self) -> None:
        stored = login_hosts(
            "a@b.c",
            ["127.0.0.1:2480", "127.0.0.1:9000", "127.0.0.1:2480"],
            password=_VALUE,
            netrc_path=self.path,
        )

        self.assertEqual(stored, ["127.0.0.1:2480", "127.0.0.1:9000"])
        self.assertEqual(credentials("127.0.0.1:2480", netrc_path=self.path)[1], _VALUE)
        self.assertEqual(credentials("127.0.0.1:9000", netrc_path=self.path)[1], _VALUE)

    def test_prompt_is_used_when_no_password_is_given(self) -> None:
        login("a@b.c", host=_HOST, netrc_path=self.path, prompt=lambda _: "typed")

        self.assertEqual(credentials(_HOST, netrc_path=self.path)[1], "typed")

    def test_invalid_credentials_are_rejected(self) -> None:
        cases: tuple[dict[str, str], ...] = (
            {"email": "   "},
            {"value": ""},
            {"value": "two words"},
        )

        for arguments in cases:
            with self.subTest(arguments=arguments), self.assertRaises(ValidationError):
                self.store(**arguments)


class NetrcContentsTest(NetrcCase):
    def test_another_machine_survives_the_rewrite(self) -> None:
        self.store(host="example.test:2480", value="first")
        self.store(host=_HOST, value="second")

        self.assertEqual(credentials("example.test:2480", netrc_path=self.path)[1], "first")
        self.assertEqual(credentials(_HOST, netrc_path=self.path)[1], "second")

    def test_relogin_replaces_the_entry(self) -> None:
        self.store(value="old")
        self.store(value="new")

        self.assertEqual(credentials(_HOST, netrc_path=self.path), ("a@b.c", "new"))

    def test_bare_hostname_entry_is_a_fallback(self) -> None:
        self.store(host="127.0.0.1")

        self.assertEqual(credentials("127.0.0.1:2480", netrc_path=self.path)[1], _VALUE)


class CredentialErrorTest(NetrcCase):
    def test_missing_file_is_reported(self) -> None:
        with self.assertRaises(AuthenticationError):
            credentials(_HOST, netrc_path=self.path)

    def test_unknown_host_is_reported(self) -> None:
        self.store()

        with self.assertRaises(AuthenticationError):
            credentials("elsewhere:2480", netrc_path=self.path)

    def test_group_readable_file_is_refused(self) -> None:
        self.store()
        self.path.chmod(0o644)

        with self.assertRaises(AuthenticationError):
            credentials(_HOST, netrc_path=self.path)
