"""Tests for uploading artifacts to the bucket."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from obstore.store import MemoryStore

from vordb.errors import ValidationError
from vordb.metadata.upload import Uploader, s3_uri


class UploadTest(unittest.TestCase):
    directory: Path

    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.source = self.directory / "ne.zip"
        self.source.write_bytes(b"payload")

    def _uploader(self, store: MemoryStore) -> Uploader:
        return Uploader("vordb", "http://127.0.0.1:9000", ("key", "secret"), store=store)

    def test_file_is_copied_to_the_bucket(self) -> None:
        store = MemoryStore()

        uri = self._uploader(store).upload(self.source, "naturalearth/ne.zip")

        self.assertEqual(uri, "s3a://vordb/naturalearth/ne.zip")
        self.assertEqual(bytes(store.get("naturalearth/ne.zip").bytes()), b"payload")

    def test_uri_rejects_empty_parts(self) -> None:
        for bucket, key in (("", "a"), ("b", "")):
            with self.subTest(bucket=bucket, key=key), self.assertRaises(ValidationError):
                s3_uri(bucket, key)

    def test_escaping_key_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            self._uploader(MemoryStore()).upload(self.source, "../escape")

    def test_missing_file_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            self._uploader(MemoryStore()).upload(self.directory / "absent", "a")

    def test_empty_bucket_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            Uploader("", "http://127.0.0.1:9000", ("key", "secret"))

    def test_tree_copies_every_file_under_a_prefix(self) -> None:
        store = MemoryStore()
        source = self.directory / "tree"
        (source / "nested").mkdir(parents=True)
        (source / "a.txt").write_bytes(b"a")
        (source / "nested" / "b.txt").write_bytes(b"b")
        (source / "._a.txt").write_bytes(b"resource fork")

        uris = self._uploader(store).upload_tree(source, "artifacts")

        self.assertEqual(
            uris, ["s3a://vordb/artifacts/a.txt", "s3a://vordb/artifacts/nested/b.txt"]
        )
        self.assertEqual(bytes(store.get("artifacts/a.txt").bytes()), b"a")
        self.assertEqual(bytes(store.get("artifacts/nested/b.txt").bytes()), b"b")

    def test_empty_tree_is_rejected(self) -> None:
        empty = self.directory / "empty"
        empty.mkdir()

        with self.assertRaises(ValidationError):
            self._uploader(MemoryStore()).upload_tree(empty, "artifacts")
