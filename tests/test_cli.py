"""Tests for the command line interface."""

from __future__ import annotations

import contextlib
import io
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from vordb.cli import main
from vordb.config import Settings
from vordb.errors import AuthenticationError, ValidationError


class SettingsCase(unittest.TestCase):
    """Points the package at temporary settings and credential files."""

    path: Path
    netrc: Path

    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "config.toml"
        self.netrc = Path(directory.name) / ".netrc"
        patcher = patch("vordb.config.CONFIG_PATH", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)
        netrc_patcher = patch("vordb.auth.NETRC_PATH", self.netrc)
        netrc_patcher.start()
        self.addCleanup(netrc_patcher.stop)

    def _run(self, *argv: str) -> str:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            main(list(argv))
        return buffer.getvalue()


class CliTest(SettingsCase):
    def test_version_is_printed(self) -> None:
        self.assertIn("vordb 0.1.0", self._run("version"))

    def test_settings_persist(self) -> None:
        cases = (("database", "other"), ("url", "http://example.test:2480"))

        for command, value in cases:
            with self.subTest(command=command):
                self._run(command, value)
                self.assertEqual(getattr(Settings.load(), command), value)

    def test_config_prints_every_setting_and_the_path(self) -> None:
        output = self._run("config")

        self.assertIn("spark_connect", output)
        self.assertIn("catalog", output)
        self.assertIn(str(self.path), output)

    def test_login_stores_credentials_for_the_configured_host(self) -> None:
        with patch("vordb.auth.getpass.getpass", return_value="typed"):
            output = self._run("login", "a@b.c")

        self.assertIn("127.0.0.1:2480", output)
        self.assertIn("127.0.0.1:9000", output)
        self.assertTrue(self.netrc.is_file())

    def test_schema_ensure_reports_the_statement_count(self) -> None:
        runtime = MagicMock()
        runtime.__enter__.return_value = runtime
        runtime.__exit__.return_value = False
        runtime.ensure_schema.return_value = 3

        with patch("vordb.cli.Vordb.connect", return_value=runtime):
            output = self._run("schema", "ensure")

        self.assertIn("3 schema statements applied", output)

    def test_metadata_download_reports_the_shapefile(self) -> None:
        result = MagicMock()
        result.shapefile = "/data/ne_10m_admin_0_countries.shp"
        result.checksum = "abcdef0123456789"

        with patch("vordb.cli.metadata_commands.download", return_value=result):
            output = self._run("metadata", "download")

        self.assertIn("/data/ne_10m_admin_0_countries.shp", output)

    def test_metadata_download_m49_reports_the_row_count(self) -> None:
        result = MagicMock(
            rows=(1, 2), checksum="abcdef0123456789", rows_file=Path("/data/un_m49.json")
        )

        with patch("vordb.cli.metadata_commands.download_m49", return_value=result):
            output = self._run("metadata", "download-m49")

        self.assertIn("2 rows", output)

    def test_metadata_build_m49_reports_the_table(self) -> None:
        result = MagicMock(table="metadata.un_m49", rows=248, run_id="abcdef123456")

        with patch("vordb.cli.metadata_commands.build_m49", return_value=result) as build:
            output = self._run("metadata", "build", "m49")

        build.assert_called_once_with(None)
        self.assertIn("metadata.un_m49: 248 rows", output)

    def test_metadata_build_h3_reports_each_table(self) -> None:
        first = MagicMock(table="metadata.polity_h3_r00", rows=10, run_id="abcdef123456")
        second = MagicMock(table="metadata.polity_h3_r01", rows=42, run_id="abcdef123456")
        levels = [0, 1]

        with patch("vordb.cli.metadata_commands.build_h3", return_value=[first, second]) as build:
            output = self._run("metadata", "build", "h3", "--resolution", "0..1")

        build.assert_called_once_with(levels)
        self.assertIn("metadata.polity_h3_r01: 42 rows", output)

    def test_graph_ingest_polities_reports_the_count(self) -> None:
        runtime = MagicMock()
        runtime.__enter__.return_value = runtime
        runtime.__exit__.return_value = False
        runtime.ensure_schema.return_value = 64
        result = MagicMock(kind="polities", resolution=None, count=258, unit="vertices")

        with (
            patch("vordb.cli.Vordb.connect", return_value=runtime),
            patch("vordb.cli.metadata_commands.spark_session") as spark,
            patch("vordb.cli.GraphIngester") as ingester,
        ):
            ingester.return_value.ingest_polities.return_value = [result]
            output = self._run("graph", "ingest", "polities")

        self.assertIn("Polity: 258 vertices", output)
        spark.assert_called_once_with()
        spark.return_value.stop.assert_called_once_with()

    def test_graph_ingest_priogrid_reports_vertices_and_edges(self) -> None:
        runtime = MagicMock()
        runtime.__enter__.return_value = runtime
        runtime.__exit__.return_value = False
        vertices = MagicMock(kind="priogrid", resolution=None, count=259200, unit="vertices")
        edges = MagicMock(kind="polity_priogrid", resolution=None, count=94730, unit="edges")

        with (
            patch("vordb.cli.Vordb.connect", return_value=runtime),
            patch("vordb.cli.metadata_commands.spark_session") as spark,
            patch("vordb.cli.GraphIngester") as ingester,
        ):
            ingester.return_value.ingest_priogrid.return_value = [vertices, edges]
            output = self._run("graph", "ingest", "priogrid")

        self.assertIn("Priogrid: 259200 vertices", output)
        self.assertIn("Polity-Priogrid: 94730 edges", output)
        spark.assert_called_once_with()

    def test_graph_ingest_h3_uses_each_resolution(self) -> None:
        runtime = MagicMock()
        runtime.__enter__.return_value = runtime
        runtime.__exit__.return_value = False
        first = MagicMock(kind="h3", resolution=0, count=122, unit="vertices")
        first_edges = MagicMock(kind="polity_h3", resolution=0, count=100, unit="edges")
        second = MagicMock(kind="h3", resolution=1, count=842, unit="vertices")
        second_edges = MagicMock(kind="polity_h3", resolution=1, count=514, unit="edges")

        with (
            patch("vordb.cli.Vordb.connect", return_value=runtime),
            patch("vordb.cli.metadata_commands.spark_session"),
            patch("vordb.cli.GraphIngester") as ingester,
        ):
            ingester.return_value.ingest_h3.side_effect = [
                [first, first_edges],
                [second, second_edges],
            ]
            output = self._run("graph", "ingest", "h3", "--resolution", "0..1")

        self.assertIn("H3 r00: 122 vertices", output)
        self.assertIn("Polity-H3 r00: 100 edges", output)
        self.assertIn("H3 r01: 842 vertices", output)
        self.assertIn("Polity-H3 r01: 514 edges", output)
        self.assertEqual(
            [call.args[0] for call in ingester.return_value.ingest_h3.call_args_list],
            [0, 1],
        )

    def test_graph_ingest_h3_edges_only_skips_cells(self) -> None:
        runtime = MagicMock()
        runtime.__enter__.return_value = runtime
        runtime.__exit__.return_value = False
        edges = MagicMock(kind="polity_h3", resolution=5, count=572220, unit="edges")

        with (
            patch("vordb.cli.Vordb.connect", return_value=runtime),
            patch("vordb.cli.metadata_commands.spark_session"),
            patch("vordb.cli.GraphIngester") as ingester,
        ):
            ingester.return_value.ingest_h3_edges.return_value = edges
            output = self._run("graph", "ingest", "h3", "--resolution", "5", "--edges-only")

        self.assertIn("Polity-H3 r05: 572220 edges", output)
        ingester.return_value.ingest_h3.assert_not_called()
        ingester.return_value.ingest_h3_edges.assert_called_once_with(5)

    def test_graph_ingest_shows_the_polity_hint(self) -> None:
        runtime = MagicMock()
        runtime.__enter__.return_value = runtime
        runtime.__exit__.return_value = False

        with (
            patch("vordb.cli.Vordb.connect", return_value=runtime),
            patch("vordb.cli.metadata_commands.spark_session"),
            patch("vordb.cli.GraphIngester") as ingester,
            contextlib.redirect_stderr(io.StringIO()) as error,
            self.assertRaises(SystemExit),
        ):
            ingester.return_value.ingest_priogrid.side_effect = ValidationError(
                "No Polity vertices found. Run `vordb graph ingest polities` first."
            )
            main(["graph", "ingest", "priogrid"])

        self.assertIn("vordb graph ingest polities", error.getvalue())

    def test_metadata_build_polities_needs_a_manifest(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(["metadata", "build", "polities"])


class CliErrorTest(SettingsCase):
    def test_unknown_command_exits(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(["mystery"])

    def test_invalid_config_file_exits(self) -> None:
        self.path.write_text('mystery = "x"\n', encoding="utf-8")

        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(["config"])

    def test_missing_credentials_exit_cleanly(self) -> None:
        with (
            patch("vordb.cli.Vordb.connect", side_effect=AuthenticationError("absent")),
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit),
        ):
            main(["schema", "ensure"])
