#!/usr/bin/env python3
"""Install vordb's version-controlled pre-commit hook."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent.parent


def git(*arguments: str) -> str:
    """Run Git and return stripped standard output."""
    executable = shutil.which("git")
    if executable is None:
        raise FileNotFoundError("Git is required to install the pre-commit hook.")

    result = subprocess.run(  # noqa: S603
        [executable, *arguments],
        cwd=PACKAGE_ROOT,
        check=True,
        stdout=subprocess.PIPE,
        text=True,
    )
    return result.stdout.strip()


def main() -> None:
    """Point the current Git repository at the shared vordb hook directory."""
    repository_root = Path(git("rev-parse", "--show-toplevel")).resolve()
    hooks_path = PACKAGE_ROOT / ".githooks"
    relative_hooks_path = Path(os.path.relpath(hooks_path, repository_root)).as_posix()
    pre_commit = hooks_path / "pre-commit"

    current_mode = pre_commit.stat().st_mode
    pre_commit.chmod(current_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    git("config", "--local", "core.hooksPath", relative_hooks_path)
    print(f"Installed vordb pre-commit hook at {relative_hooks_path}.")


if __name__ == "__main__":
    main()
