"""Tests for the elapsed-time spinner."""

from __future__ import annotations

import time
import unittest

from vordb.progress import spinner


class SpinnerTest(unittest.TestCase):
    def test_disabled_spinner_runs_the_body(self) -> None:
        seen: list[str] = []
        with spinner("ignored", enabled=False):
            seen.append("ran")
        self.assertEqual(seen, ["ran"])

    def test_spinner_tolerates_a_long_call(self) -> None:
        with spinner("test", delay=0.0, interval=0.01):
            time.sleep(0.05)
