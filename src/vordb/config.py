"""User settings persisted in ``~/vordb/config.toml``.

The package reads no environment variables. Credentials live in ``~/.netrc``;
non-secret settings live in this file and are managed by the ``vordb`` command.
"""

from __future__ import annotations

import json
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from vordb.errors import ValidationError

HOME_DIR: Path = Path.home() / "vordb"
CONFIG_PATH: Path = HOME_DIR / "config.toml"

_FIELD_NAMES: tuple[str, ...] = (
    "url",
    "database",
    "spark_connect",
    "catalog",
    "s3_endpoint",
    "bucket",
)
_DIRECTORY_MODE = 0o700
_FILE_MODE = 0o600


@dataclass(frozen=True, slots=True)
class Settings:
    """Non-secret client settings for one VORDB deployment."""

    url: str = "http://127.0.0.1:2480"
    database: str = "vordb"
    spark_connect: str = "sc://127.0.0.1:15002"
    catalog: str = "vordb"
    s3_endpoint: str = "http://127.0.0.1:9000"
    bucket: str = "vordb"

    @classmethod
    def default_path(cls) -> Path:
        """Return the settings file location for this user."""
        return CONFIG_PATH

    @classmethod
    def load(cls, path: Path | None = None) -> Settings:
        """Return settings from ``path``, creating the file with defaults when absent."""
        target = _resolve(path)
        if not target.is_file():
            settings = cls()
            settings.save(target)
            return settings

        base = cls()
        parsed = _read(target)
        unexpected = set(parsed) - set(_FIELD_NAMES)
        if unexpected:
            raise ValidationError(f"Unknown settings in {target}: {sorted(unexpected)}")

        changed: dict[str, str] = {}
        for name in _FIELD_NAMES:
            if name not in parsed:
                continue
            raw = parsed[name]
            if not isinstance(raw, str):
                raise ValidationError(f"Setting {name!r} in {target} must be a string")
            changed[name] = raw

        return replace(base, **changed)

    def save(self, path: Path | None = None) -> None:
        """Write settings atomically to ``path`` with restrictive permissions."""
        target = _resolve(path)
        target.parent.mkdir(mode=_DIRECTORY_MODE, parents=True, exist_ok=True)
        body = "".join(
            f"{name} = {json.dumps(getattr(self, name), ensure_ascii=False)}\n"
            for name in _FIELD_NAMES
        )
        temporary = target.with_name(f"{target.name}.tmp")
        temporary.write_text(body, encoding="utf-8")
        temporary.chmod(_FILE_MODE)
        temporary.replace(target)

    def updated(self, **changes: str) -> Settings:
        """Return a copy with ``changes`` applied, rejecting unknown fields."""
        unexpected = set(changes) - set(_FIELD_NAMES)
        if unexpected:
            raise ValidationError(f"Unknown settings: {sorted(unexpected)}")
        return replace(self, **changes)


def _resolve(path: Path | None) -> Path:
    return CONFIG_PATH if path is None else path


def _read(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise ValidationError(f"Cannot parse {path}: {exc}") from exc
