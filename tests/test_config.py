"""Tests for the persisted settings file."""

from __future__ import annotations

import stat
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from vordb.config import Settings
from vordb.errors import ValidationError


class SettingsFileTest(unittest.TestCase):
    path: Path

    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "config.toml"

    def test_missing_file_is_created_with_defaults(self) -> None:
        settings = Settings.load(self.path)

        self.assertTrue(self.path.is_file())
        self.assertEqual(settings.database, "vordb")

    def test_saved_values_round_trip(self) -> None:
        Settings().updated(database="other").save(self.path)

        self.assertEqual(Settings.load(self.path).database, "other")

    def test_file_is_owner_only(self) -> None:
        Settings().save(self.path)

        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    def test_unknown_setting_is_rejected(self) -> None:
        self.path.write_text('mystery = "x"\n', encoding="utf-8")

        with self.assertRaises(ValidationError):
            Settings.load(self.path)

    def test_unknown_field_cannot_be_set(self) -> None:
        with self.assertRaises(ValidationError):
            Settings().updated(mystery="x")
