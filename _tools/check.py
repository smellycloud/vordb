#!/usr/bin/env python3
"""Run every vordb package quality gate."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent.parent
WORKSPACE_ROOT = PACKAGE_ROOT.parent


def run(command: list[str], *, env: dict[str, str] | None = None) -> None:
    """Run one quality command from the package root."""
    print("+", " ".join(command), flush=True)
    # Every command is assembled by this package-owned quality-gate list.
    subprocess.run(command, cwd=PACKAGE_ROOT, env=env, check=True)  # noqa: S603


def local_jscpd() -> Path:
    """Return the installed local jscpd executable."""
    binary = PACKAGE_ROOT / "node_modules" / ".bin" / ("jscpd.cmd" if os.name == "nt" else "jscpd")
    if not binary.is_file():
        raise FileNotFoundError("jscpd is not installed; run `npm install` in the vordb directory.")
    return binary


def tests_environment() -> dict[str, str]:
    """Build an environment that imports the source-layout package."""
    env = os.environ.copy()
    source_path = str(PACKAGE_ROOT / "src")
    if env.get("PYTHONPATH"):
        env["PYTHONPATH"] = f"{source_path}{os.pathsep}{env['PYTHONPATH']}"
    else:
        env["PYTHONPATH"] = source_path
    return env


def main() -> None:
    """Run all checks required before a vordb commit."""
    run([sys.executable, "-m", "ruff", "check", "."])
    run([sys.executable, "-m", "ruff", "format", "--check", "."])
    run([sys.executable, "-m", "mypy", "src", "tests", "_tools"])
    run(
        [
            sys.executable,
            "-m",
            "unittest",
            "discover",
            "-s",
            str(PACKAGE_ROOT / "tests"),
        ],
        env=tests_environment(),
    )
    run([str(local_jscpd()), "--config", ".jscpd.json", "src", "tests", "_tools"])

    with tempfile.TemporaryDirectory(prefix="vordb-wheel-check-") as wheel_dir:
        run(
            [
                sys.executable,
                str(PACKAGE_ROOT / "_tools" / "build_wheel.py"),
                "--wheel-dir",
                wheel_dir,
            ]
        )

    links = WORKSPACE_ROOT / "_tools" / "links.py"
    if links.is_file():
        run(
            [
                sys.executable,
                str(links),
                str(WORKSPACE_ROOT),
                "--skip",
                "vordb-old",
            ]
        )

    shutil.rmtree(PACKAGE_ROOT / ".mypy_cache", ignore_errors=True)
    shutil.rmtree(PACKAGE_ROOT / ".ruff_cache", ignore_errors=True)


if __name__ == "__main__":
    main()
