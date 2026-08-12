"""One-time migration of legacy Gmail app passwords into Windows Credential Manager."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from src.mcp.tools.gmail import WindowsCredentialStore


def _read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        values[key.strip()] = value
    return values


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    args = parser.parse_args()
    source = args.source.resolve()
    if not source.is_file():
        raise SystemExit("Legacy Gmail environment file was not found")

    values = _read_env(source)
    store = WindowsCredentialStore()
    migrated = []
    for key, email_address in values.items():
        match = re.fullmatch(r"REN_GMAIL_([A-Z0-9_-]+)_EMAIL", key)
        if not match:
            continue
        alias = match.group(1).casefold()
        password = values.get(f"REN_GMAIL_{match.group(1)}_APP_PASSWORD", "")
        if email_address and password:
            store.set(alias, email_address, password)
            migrated.append(alias)

    if not migrated:
        raise SystemExit("No complete Gmail account entries were found")
    print("Migrated Gmail aliases securely: " + ", ".join(sorted(migrated)))
    print("No passwords were copied into the Ren AI project or configuration files.")


if __name__ == "__main__":
    main()
