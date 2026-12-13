"""Interactively generate the PBKDF2 password hash for the PWA login.

Run from the project root:
    .\\.venv\\Scripts\\python.exe scripts\\create_password_hash.py

The plaintext password is never written to disk by this script.
"""
from getpass import getpass
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api_server.security import hash_password  # noqa: E402


def main() -> None:
    password = getpass("Set PWA password (minimum 12 characters): ")
    confirm = getpass("Confirm PWA password: ")
    if password != confirm:
        raise SystemExit("Passwords do not match.")
    try:
        print("\nCOPILOT_MONITOR_PASSWORD_HASH=" + hash_password(password))
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print("\nCopy the hash above into your local .env. Do not store the plaintext password.")


if __name__ == "__main__":
    main()
