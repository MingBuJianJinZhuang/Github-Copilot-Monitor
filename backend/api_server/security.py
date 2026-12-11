"""Single-account browser session authentication for the PWA."""
from __future__ import annotations
import base64, hashlib, hmac, os, re, secrets, sqlite3, time
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated
from fastapi import Depends, HTTPException, Request
from fastapi.responses import Response

SESSION_COOKIE = "copilot_monitor_session"
CSRF_COOKIE = "copilot_monitor_csrf"
CSRF_HEADER = "X-CSRF-Token"
SESSION_TTL_SECONDS = int(os.environ.get("SESSION_TTL_SECONDS", "604800"))
_LOGIN_ATTEMPTS: dict[str, list[float]] = {}

def require_setting(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise HTTPException(503, "Service configuration is incomplete")
    return value

def monitored_account() -> str:
    username = require_setting("COPILOT_GITHUB_USERNAME").lower()
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?", username):
        raise HTTPException(503, "Service configuration is incomplete")
    return username

def _session_db() -> Path:
    configured = os.environ.get("SESSION_DB_PATH", "").strip()
    return Path(configured) if configured else Path(__file__).resolve().parents[1] / "sessions.sqlite3"

@contextmanager
def _connect():
    path = _session_db()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    try:
        connection.execute("""CREATE TABLE IF NOT EXISTS web_sessions (
            session_id TEXT PRIMARY KEY, created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL
        )""")
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

def _secret() -> bytes:
    value = require_setting("SESSION_SIGNING_SECRET")
    if len(value) < 32:
        raise HTTPException(503, "Service configuration is incomplete")
    return value.encode("utf-8")

def _password_matches(password: str) -> bool:
    encoded = require_setting("COPILOT_MONITOR_PASSWORD_HASH")
    try:
        algorithm, rounds, salt, expected = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
            base64.urlsafe_b64decode(salt.encode()), int(rounds))
        return hmac.compare_digest(base64.urlsafe_b64encode(actual).decode(), expected)
    except (ValueError, TypeError):
        return False

def hash_password(password: str, iterations: int = 600_000) -> str:
    if len(password) < 12:
        raise ValueError("Password must contain at least 12 characters")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return "pbkdf2_sha256$" + str(iterations) + "$" + base64.urlsafe_b64encode(salt).decode() + "$" + base64.urlsafe_b64encode(digest).decode()

def _csrf_value(nonce: str) -> str:
    signature = hmac.new(_secret(), nonce.encode(), hashlib.sha256).hexdigest()
    return nonce + "." + signature

def issue_csrf(response: Response, request: Request) -> dict[str, str]:
    nonce = request.cookies.get(CSRF_COOKIE)
    if not nonce or not re.fullmatch(r"[A-Za-z0-9_-]{40,}", nonce):
        nonce = secrets.token_urlsafe(32)
    secure = os.environ.get("SESSION_COOKIE_SECURE", "true").lower() == "true"
    response.set_cookie(CSRF_COOKIE, nonce, httponly=False, secure=secure, samesite="lax", path="/", max_age=SESSION_TTL_SECONDS)
    return {"csrf_token": _csrf_value(nonce)}

def validate_csrf(request: Request) -> None:
    origin = request.headers.get("origin")
    if origin:
        from urllib.parse import urlsplit
        if urlsplit(origin).netloc.lower() != request.headers.get("host", "").lower():
            raise HTTPException(403, "Cross-origin request rejected")
    nonce = request.cookies.get(CSRF_COOKIE, "")
    supplied = request.headers.get(CSRF_HEADER, "")
    if not nonce or not supplied or not hmac.compare_digest(_csrf_value(nonce), supplied):
        raise HTTPException(403, "CSRF validation failed")

def create_session() -> tuple[str, int]:
    session_id = secrets.token_urlsafe(48)
    now = int(time.time())
    expires = now + SESSION_TTL_SECONDS
    with _connect() as connection:
        connection.execute("DELETE FROM web_sessions WHERE expires_at <= ?", (now,))
        connection.execute("INSERT INTO web_sessions VALUES (?, ?, ?)", (session_id, now, expires))
    return session_id, expires

def session_is_valid(session_id: str | None) -> bool:
    if not session_id:
        return False
    now = int(time.time())
    with _connect() as connection:
        row = connection.execute("SELECT expires_at FROM web_sessions WHERE session_id = ?", (session_id,)).fetchone()
        if not row:
            return False
        if row[0] <= now:
            connection.execute("DELETE FROM web_sessions WHERE session_id = ?", (session_id,))
            return False
    return True

def revoke_session(session_id: str | None) -> None:
    if session_id:
        with _connect() as connection:
            connection.execute("DELETE FROM web_sessions WHERE session_id = ?", (session_id,))

def require_session(request: Request) -> None:
    if not session_is_valid(request.cookies.get(SESSION_COOKIE)):
        raise HTTPException(401, "Authentication required")

def login_allowed(client_ip: str) -> bool:
    now = time.time()
    attempts = [stamp for stamp in _LOGIN_ATTEMPTS.get(client_ip, []) if now - stamp < 900]
    _LOGIN_ATTEMPTS[client_ip] = attempts
    return len(attempts) < 8

def record_login_failure(client_ip: str) -> None:
    _LOGIN_ATTEMPTS.setdefault(client_ip, []).append(time.time())
