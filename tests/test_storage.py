"""Tests for the obstore transfer helpers."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from obstore.store import HTTPStore, MemoryStore, S3Store

from vordb.errors import ValidationError
from vordb.storage import DEFAULT_USER_AGENT, download, put_file, s3_store, store_for


class StorageTest(unittest.TestCase):
    directory: Path

    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def test_store_for_uses_the_url_scheme(self) -> None:
        self.assertIsInstance(store_for("memory://"), MemoryStore)

    def test_http_store_sends_a_browser_user_agent(self) -> None:
        store = store_for("https://example.test")
        assert isinstance(store, HTTPStore)
        options = store.client_options
        assert options is not None
        self.assertEqual(options.get("user_agent"), DEFAULT_USER_AGENT)

    def test_s3_store_is_path_style_with_http_enabled(self) -> None:
        store = s3_store("vordb", "http://127.0.0.1:9000", ("key", "secret"))

        self.assertIsInstance(store, S3Store)
        self.assertEqual(store.config["endpoint"], "http://127.0.0.1:9000")
        options = store.client_options
        assert options is not None
        self.assertTrue(options.get("allow_http"))

    def test_download_streams_every_chunk_to_disk(self) -> None:
        store = MemoryStore()
        store.put("nested/archive.zip", b"payload")
        target = self.directory / "downloads" / "archive.zip"

        written = download("memory://", target, store=store, key="nested/archive.zip", chunk_size=2)

        self.assertEqual(written, 7)
        self.assertEqual(target.read_bytes(), b"payload")

    def test_put_file_streams_every_chunk_to_the_store(self) -> None:
        store = MemoryStore()
        source = self.directory / "archive.zip"
        source.write_bytes(b"payload")

        written = put_file(store, source, "nested/archive.zip", chunk_size=2)

        self.assertEqual(written, 7)
        self.assertEqual(bytes(store.get("nested/archive.zip").bytes()), b"payload")

    def test_put_file_rejects_a_missing_file(self) -> None:
        with self.assertRaises(ValidationError):
            put_file(MemoryStore(), self.directory / "absent", "a")
