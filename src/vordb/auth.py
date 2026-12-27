"""Credentials from ``~/.netrc``.

The package reads no environment variables. ``vordb login`` writes one entry to
``~/.netrc``, keyed by the endpoint's ``host:port``, and every client call reads
that entry back.

The file is rewritten whole, because :mod:`netrc` can parse but not save. Other
machines, the ``default`` entry and macros survive the rewrite; comments do not.
"""

from __future__ import annotations

import getpass
import netrc
import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TypeAlias
from urllib.parse import urlsplit

from vordb.config import Settings
from vordb.errors import AuthenticationError, ValidationError

NETRC_PATH: Path = Path.home() / ".netrc"
"""Credential file. Never commit or print it."""

_FILE_MODE = 0o600
_INSECURE_BITS = 0o077

Auth: TypeAlias = tuple[str | None, str | None, str | None]
"""``(login, account, password)`` as :mod:`netrc` stores it."""

__all__ = ["NETRC_PATH", "credentials", "host_from_url", "login", "login_hosts"]


def host_from_url(url: str) -> str:
    """Return the ``host:port`` used as the netrc machine name."""
    candidate = url if "//" in url else f"//{url}"
    netloc = urlsplit(candidate).netloc
    if not netloc:
        raise ValidationError(f"Cannot read a host from {url!r}")
    return netloc


def login(
    email: str,
    *,
    password: str | None = None,
    host: str | None = None,
    netrc_path: Path | None = None,
    prompt: Callable[[str], str] | None = None,
) -> str:
    """Store one credential and return the host it was stored for.

    Args:
        email: Login name, normally an email address.
        password: Password. Asked for interactively when omitted.
        host: Override the ``host:port`` taken from the configured URL.
        netrc_path: Override the credential file, used by tests.
        prompt: Password reader, defaulting to :func:`getpass.getpass`.

    Raises:
        AuthenticationError: The file cannot be written securely.
        ValidationError: The email or host is empty.
    """
    return login_hosts(
        email,
        [host or _default_host()],
        password=password,
        netrc_path=netrc_path,
        prompt=prompt,
    )[0]


def login_hosts(
    email: str,
    hosts: list[str],
    *,
    password: str | None = None,
    netrc_path: Path | None = None,
    prompt: Callable[[str], str] | None = None,
) -> list[str]:
    """Store the same credential for several endpoints and return their hosts.

    The password is read once, so one ``vordb login`` covers the ArcadeDB URL
    and the RustFS S3 endpoint. Endpoints remain in ``config.toml``; this
    function writes credentials only to ``~/.netrc``.

    Raises:
        AuthenticationError: The file cannot be written securely.
        ValidationError: The email or a host is empty.
    """
    login_name = _require_token(email, "email")
    machines = list(dict.fromkeys(_require_token(host, "host") for host in hosts))
    if not machines:
        raise ValidationError("at least one host is required")
    secret = (
        password
        if password is not None
        else (prompt or getpass.getpass)(f"Password for {login_name}: ")
    )
    if not secret:
        raise ValidationError("password must not be empty")
    _require_token(secret, "password")

    path = netrc_path or NETRC_PATH
    entries, macros = _existing(path)
    for machine in machines:
        entries[machine] = (login_name, None, secret)
    _write(path, entries, macros)
    return machines


def credentials(
    host: str | None = None,
    *,
    netrc_path: Path | None = None,
) -> tuple[str, str]:
    """Return ``(login, password)`` for the host.

    Falls back to the bare hostname when no ``host:port`` entry exists.

    Raises:
        AuthenticationError: The file is missing, insecure or has no entry.
    """
    machine = _require_token(host or _default_host(), "host")
    parsed = _parse(netrc_path or NETRC_PATH)
    found = parsed.authenticators(machine)
    if found is None and ":" in machine:
        found = parsed.authenticators(machine.split(":", maxsplit=1)[0])
    if found is None or not found[0] or found[2] is None:
        raise AuthenticationError(f"No credentials for {machine}; run `vordb login`")
    return found[0], found[2]


def _default_host() -> str:
    return host_from_url(Settings.load().url)


def _require_token(value: str, name: str) -> str:
    text = value.strip()
    if not text:
        raise ValidationError(f"{name} must not be empty")
    if any(character.isspace() for character in text) or "#" in text:
        raise ValidationError(f"{name} must not contain whitespace or '#'")
    return text


def _parse(path: Path) -> netrc.netrc:
    _require_secure(path)
    try:
        return netrc.netrc(str(path))
    except netrc.NetrcParseError as exc:
        raise AuthenticationError(f"Cannot parse {path}: {exc.msg}") from exc


def _require_secure(path: Path) -> None:
    if not path.is_file():
        raise AuthenticationError(f"{path} does not exist; run `vordb login`")
    status = path.stat()
    if hasattr(os, "getuid") and status.st_uid != os.getuid():
        raise AuthenticationError(f"{path} is owned by another user")
    if status.st_mode & _INSECURE_BITS:
        raise AuthenticationError(f"{path} must not be readable by group or others")


def _existing(path: Path) -> tuple[dict[str, Auth], dict[str, list[str]]]:
    if not path.is_file():
        return {}, {}
    parsed = _parse(path)
    return dict(parsed.hosts), dict(parsed.macros)


def _write(path: Path, hosts: Mapping[str, Auth], macros: Mapping[str, list[str]]) -> None:
    body = _render(hosts, macros)
    temporary = path.with_name(f"{path.name}.tmp")
    temporary.write_text(body, encoding="utf-8")
    temporary.chmod(_FILE_MODE)
    temporary.replace(path)


def _render(hosts: Mapping[str, Auth], macros: Mapping[str, list[str]]) -> str:
    lines: list[str] = []
    for machine, (login_name, account, password) in hosts.items():
        lines.append(f"machine {machine}")
        for key, value in (("login", login_name), ("account", account), ("password", password)):
            if value:
                lines.append(f"  {key} {value}")
    for name, values in macros.items():
        lines.append(f"macdef {name}")
        lines.extend(values)
    return "\n".join(lines) + "\n"
