#!/usr/bin/env python3
"""Build a clean vordb wheel outside the external macOS source volume."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

IGNORED_NAMES = {
    ".git",
    ".mypy_cache",
    ".pytest_cache",
    ".venv",
    "__pycache__",
    "build",
    "dist",
}


def ignore_metadata(_path: str, names: list[str]) -> set[str]:
    """Exclude metadata and generated files from the staged wheel source."""
    return {
        name
        for name in names
        if name in IGNORED_NAMES
        or name.startswith("._")
        or name.endswith((".egg-info", ".pyc", ".pyo"))
    }


def build_wheel(wheel_dir: Path) -> None:
    """Build a wheel from a clean temporary copy of the package."""
    source = Path(__file__).resolve().parent.parent
    wheel_dir = wheel_dir.resolve()
    wheel_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="vordb-wheel-") as temporary_dir:
        staged_source = Path(temporary_dir) / "vordb"
        shutil.copytree(
            source,
            staged_source,
            copy_function=shutil.copyfile,
            ignore=ignore_metadata,
        )
        # Command arguments are fixed by this tool; no caller-provided command is executed.
        subprocess.run(  # noqa: S603
            [
                sys.executable,
                "-m",
                "pip",
                "wheel",
                "--no-deps",
                "--wheel-dir",
                str(wheel_dir),
                str(staged_source),
            ],
            check=True,
            env={**os.environ, "COPYFILE_DISABLE": "1"},
        )


def parse_args() -> argparse.Namespace:
    """Parse wheel build arguments."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--wheel-dir",
        type=Path,
        default=Path(tempfile.gettempdir()) / "vordb-wheel",
    )
    return parser.parse_args()


def main() -> None:
    """Build the wheel using command-line arguments."""
    args = parse_args()
    build_wheel(args.wheel_dir)


if __name__ == "__main__":
    main()
