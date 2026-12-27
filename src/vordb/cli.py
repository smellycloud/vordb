"""Command line interface for VORDB settings.

Settings are read from and written to ``~/vordb/config.toml``. ``vordb login``
writes credentials only to ``~/.netrc``: by default it stores the same login for
the configured ArcadeDB URL and the configured RustFS S3 endpoint.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from vordb import __version__
from vordb.auth import host_from_url, login_hosts
from vordb.config import Settings
from vordb.errors import ValidationError, VordbError
from vordb.graph.ingest import GraphIngester
from vordb.metadata import commands as metadata_commands
from vordb.runtime import Vordb

_FIELD_BY_COMMAND: dict[str, str] = {
    "url": "url",
    "database": "database",
    "spark": "spark_connect",
    "catalog": "catalog",
    "s3": "s3_endpoint",
    "bucket": "bucket",
}

_SETTING_HELP: dict[str, str] = {
    "url": "ArcadeDB HTTP endpoint",
    "database": "ArcadeDB database name",
    "spark": "Spark Connect URL",
    "catalog": "Iceberg catalog name",
    "s3": "RustFS S3 endpoint",
    "bucket": "RustFS bucket for Spark artifacts",
}


def main(argv: Sequence[str] | None = None) -> None:
    """Run the ``vordb`` command line."""
    arguments = _build_parser().parse_args(argv)
    try:
        _dispatch(arguments)
    except VordbError as exc:
        sys.stderr.write(f"vordb: {exc}\n")
        raise SystemExit(1) from exc


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="vordb", description="VORDB client settings.")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("config", help="print effective settings")
    commands.add_parser("version", help="print the package version")

    login_parser = commands.add_parser("login", help="store credentials in ~/.netrc")
    login_parser.add_argument("email", help="login name, normally an email address")
    login_parser.add_argument("--host", default=None, help="host:port to store it for")

    schema_parser = commands.add_parser("schema", help="manage the graph schema")
    schema_commands = schema_parser.add_subparsers(dest="schema_command", required=True)
    schema_commands.add_parser("ensure", help="create missing types, properties and indexes")

    graph_parser = commands.add_parser("graph", help="ingest spatial metadata into ArcadeDB")
    graph_commands = graph_parser.add_subparsers(dest="graph_command", required=True)
    graph_ingest = graph_commands.add_parser(
        "ingest", help="create spatial vertices and polity-to-cell edges"
    )
    graph_ingest.add_argument("kind", choices=("polities", "priogrid", "h3", "all"))
    graph_ingest.add_argument("--resolution", default="0..6", help="H3 levels, e.g. 3, 0..6, 0,2,6")
    graph_ingest.add_argument(
        "--batch-size", type=int, default=20_000, help="vertices per ArcadeDB write"
    )
    graph_ingest.add_argument(
        "--edge-batch-size", type=int, default=20_000, help="edges per ArcadeDB write"
    )
    graph_ingest.add_argument(
        "--edges-only",
        action="store_true",
        help="rebuild H3 polity edges without rewriting the cell vertices",
    )

    metadata_parser = commands.add_parser("metadata", help="build the spatial metadata tables")
    metadata_commands = metadata_parser.add_subparsers(dest="metadata_command", required=True)
    downloader = metadata_commands.add_parser("download", help="fetch the Natural Earth source")
    downloader.add_argument("--target", default=None, help="directory to unpack into")
    m49_downloader = metadata_commands.add_parser(
        "download-m49", help="fetch the UN M49 overview page"
    )
    m49_downloader.add_argument("--target", default=None, help="directory to store the page in")
    uploader = metadata_commands.add_parser("upload", help="copy a file into the S3 bucket")
    uploader.add_argument("path", help="local file to upload")
    uploader.add_argument("--key", required=True, help="object key inside the bucket")
    builder = metadata_commands.add_parser("build", help="build one metadata table set")
    builder.add_argument("kind", choices=("polities", "priogrid", "h3", "m49"))
    builder.add_argument(
        "--manifest", default=None, help="provenance.json of the downloaded source"
    )
    builder.add_argument(
        "--source", default=None, help="shapefile path as the Spark server sees it"
    )
    builder.add_argument("--resolution", default="0..6", help="H3 resolution, e.g. 3, 0..6, 0,2,6")

    for name, help_text in _SETTING_HELP.items():
        setter = commands.add_parser(name, help=help_text)
        setter.add_argument("value", help=help_text)

    return parser


def _dispatch(arguments: argparse.Namespace) -> None:
    command: str = arguments.command
    if command == "version":
        sys.stdout.write(f"vordb {__version__}\n")
        return
    if command == "login":
        settings = Settings.load()
        hosts = (
            [arguments.host]
            if arguments.host
            else [
                host_from_url(settings.url),
                host_from_url(settings.s3_endpoint),
            ]
        )
        stored = login_hosts(arguments.email, hosts)
        sys.stdout.write(f"credentials stored for {', '.join(stored)}\n")
        return
    if command == "schema":
        _ensure_schema()
        return
    if command == "graph":
        _run_graph(arguments)
        return
    if command == "metadata":
        _run_metadata(arguments)
        return

    settings = Settings.load()
    if command == "config":
        _write_settings(settings)
        return

    field = _FIELD_BY_COMMAND[command]
    updated = settings.updated(**{field: arguments.value})
    updated.save()
    sys.stdout.write(f"{field} = {getattr(updated, field)}\n")


def _ensure_schema() -> None:
    with Vordb.connect() as runtime:
        count = runtime.ensure_schema()
    sys.stdout.write(f"{count} schema statements applied\n")


def _run_graph(arguments: argparse.Namespace) -> None:
    kind: str = arguments.kind
    if arguments.edges_only and kind != "h3":
        raise ValidationError("--edges-only is only valid with h3")
    levels = (
        metadata_commands.parse_resolutions(arguments.resolution) if kind in {"h3", "all"} else []
    )
    spark = (
        metadata_commands.spark_session() if kind in {"polities", "priogrid", "h3", "all"} else None
    )
    try:
        with Vordb.connect(timeout=3600) as runtime:
            runtime.ensure_schema()
            ingester = GraphIngester(
                runtime.client,
                spark,
                catalog=Settings.load().catalog,
                batch_size=arguments.batch_size,
                edge_batch_size=arguments.edge_batch_size,
            )
            if kind == "polities":
                results = ingester.ingest_polities()
            elif kind == "priogrid":
                results = ingester.ingest_priogrid()
            elif kind == "h3":
                if arguments.edges_only:
                    results = [ingester.ingest_h3_edges(level) for level in levels]
                else:
                    results = [item for level in levels for item in ingester.ingest_h3(level)]
            else:
                results = ingester.ingest_all(levels)
    finally:
        close = getattr(spark, "stop", None)
        if callable(close):
            close()
    names = {
        "polities": "Polity",
        "priogrid": "Priogrid",
        "h3": "H3",
        "polity_priogrid": "Polity-Priogrid",
        "polity_h3": "Polity-H3",
    }
    for result in results:
        suffix = f" r{result.resolution:02d}" if result.resolution is not None else ""
        sys.stdout.write(f"{names[result.kind]}{suffix}: {result.count} {result.unit}\n")


def _run_metadata(arguments: argparse.Namespace) -> None:
    action: str = arguments.metadata_command
    if action == "download":
        result = metadata_commands.download(Path(arguments.target) if arguments.target else None)
        sys.stdout.write(f"{result.shapefile} ({result.checksum[:16]}…)\n")
        return
    if action == "download-m49":
        record = metadata_commands.download_m49(
            Path(arguments.target) if arguments.target else None
        )
        sys.stdout.write(f"{record.rows_file} ({len(record.rows)} rows, {record.checksum[:16]}…)\n")
        return
    if action == "upload":
        uris = metadata_commands.upload(Path(arguments.path), arguments.key)
        for uri in uris:
            sys.stdout.write(f"{uri}\n")
        return
    _run_metadata_build(arguments)


def _run_metadata_build(arguments: argparse.Namespace) -> None:
    kind: str = arguments.kind
    if kind == "m49":
        manifest = Path(arguments.manifest) if arguments.manifest else None
        results = [metadata_commands.build_m49(manifest)]
    elif kind == "polities":
        if not arguments.manifest:
            raise ValidationError("--manifest is required for polities")
        results = metadata_commands.build_polities(
            Path(arguments.manifest), source=arguments.source
        )
    elif kind == "priogrid":
        results = [metadata_commands.build_priogrid()]
    else:
        levels = metadata_commands.parse_resolutions(arguments.resolution)
        results = metadata_commands.build_h3(levels)
    for result in results:
        sys.stdout.write(f"{result.table}: {result.rows} rows ({result.run_id[:8]})\n")


def _write_settings(settings: Settings) -> None:
    lines = [f"# {Settings.default_path()}"]
    lines.extend(f"{name} = {getattr(settings, name)}" for name in _FIELD_BY_COMMAND.values())
    sys.stdout.write("\n".join(lines) + "\n")
