from __future__ import annotations
from collections import defaultdict
from datetime import datetime
from functools import lru_cache
import logging
import os
from threading import Lock
from pathlib import Path
from typing import Annotated

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from supabase import Client, create_client

load_dotenv()
import database
from api_client import get_copilot_data
from core_logic import build_desktop_payload
from .schemas import BilledModel, CurrentUsage, DailyUsage, Health, History, ModelUsage, Quota
from .security import (
    CSRF_COOKIE, SESSION_COOKIE, SESSION_TTL_SECONDS, create_session,
    issue_csrf, login_allowed, monitored_account, record_login_failure,
    require_session, require_setting, revoke_session, validate_csrf,
    _password_matches, session_is_valid,
)

logger = logging.getLogger(__name__)
app = FastAPI(title="Copilot Monitor API", version="0.2.0")
_refresh_lock = Lock()
FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"

def secure_cookie() -> bool:
    return os.environ.get("SESSION_COOKIE_SECURE", "true").lower() == "true"

class LoginBody(BaseModel):
    password: str

@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/") or request.url.path in {"/", "/login.html"}:
        response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return response

@app.get("/api/health", response_model=Health)
def health() -> Health:
    return Health()

@app.get("/api/auth/csrf")
def csrf(request: Request, response: Response):
    return issue_csrf(response, request)

@app.post("/api/auth/login")
def login(body: LoginBody, request: Request, response: Response):
    validate_csrf(request)
    client_ip = request.client.host if request.client else "unknown"
    if not login_allowed(client_ip):
        raise HTTPException(429, "Too many login attempts. Try again later.")
    if len(body.password) > 1024 or not _password_matches(body.password):
        record_login_failure(client_ip)
        raise HTTPException(401, "Invalid password")
    session_id, _ = create_session()
    response.set_cookie(SESSION_COOKIE, session_id, httponly=True, secure=secure_cookie(),
                        samesite="lax", path="/", max_age=SESSION_TTL_SECONDS)
    response.delete_cookie(CSRF_COOKIE, path="/", secure=secure_cookie(), samesite="lax")
    return {"authenticated": True, "username": monitored_account()}

@app.get("/api/auth/me")
def auth_me(request: Request):
    return {"authenticated": session_is_valid(request.cookies.get(SESSION_COOKIE)),
            "username": monitored_account()}

@app.post("/api/auth/logout")
def logout(request: Request, response: Response, _: Annotated[None, Depends(require_session)]):
    validate_csrf(request)
    revoke_session(request.cookies.get(SESSION_COOKIE))
    response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, secure=secure_cookie(), samesite="lax")
    response.delete_cookie(CSRF_COOKIE, path="/", secure=secure_cookie(), samesite="lax")
    return {"authenticated": False}

def _current_usage(quota: dict | None, models: dict, total: float, now: datetime) -> CurrentUsage:
    current_quota = (
        Quota.model_validate(build_desktop_payload(quota, {}, 0.0)["quota"])
        if quota is not None else None
    )
    return CurrentUsage(
        quota=current_quota,
        billed_credits=total,
        models=[
            ModelUsage(name=name, billed_credits=stats["gross_quantity"], percentage=stats["percentage"])
            for name, stats in sorted(
                models.items(), key=lambda item: item[1]["gross_quantity"], reverse=True
            )
        ],
        updated_at=now,
    )


@app.get("/api/usage", response_model=CurrentUsage, dependencies=[Depends(require_session)])
def usage() -> CurrentUsage:
    username = monitored_account()
    token = require_setting("COPILOT_GITHUB_TOKEN")
    now = datetime.now().astimezone()
    try:
        quota, models, total = get_copilot_data(username, token, now.date())
        return _current_usage(quota, models, total, now)
    except Exception as error:
        logger.warning("GitHub usage unavailable (%s)", type(error).__name__)
        raise HTTPException(502, "GitHub usage is unavailable") from None


@app.post("/api/refresh", response_model=CurrentUsage)
def refresh(
    request: Request,
    _: Annotated[None, Depends(require_session)],
) -> CurrentUsage:
    """Force a fresh GitHub collection and persist the daily snapshot to Supabase."""
    validate_csrf(request)
    if not _refresh_lock.acquire(blocking=False):
        raise HTTPException(409, "A data refresh is already running. Please wait.")

    try:
        username = monitored_account()
        token = require_setting("COPILOT_GITHUB_TOKEN")
        now = datetime.now().astimezone()

        try:
            quota, models, total = get_copilot_data(username, token, now.date())
        except Exception as error:
            logger.warning("GitHub refresh failed (%s)", type(error).__name__)
            raise HTTPException(502, "GitHub data refresh failed") from None

        model_usage = {
            name: stats["gross_quantity"] for name, stats in models.items()
        }
        try:
            client = history_client(
                require_setting("SUPABASE_URL"),
                require_setting("SUPABASE_SERVICE_ROLE_KEY"),
            )
            database.save_daily_usage(
                username, now, quota, total, model_usage, client=client
            )
        except Exception as error:
            logger.warning("Persisting refreshed usage failed (%s)", type(error).__name__)
            raise HTTPException(503, "Data was collected but could not be saved to history") from None

        return _current_usage(quota, models, total, now)
    finally:
        _refresh_lock.release()

@lru_cache(maxsize=1)
def history_client(url: str, key: str) -> Client:
    return create_client(url, key)

@app.get("/api/history", response_model=History, dependencies=[Depends(require_session)])
def history(year: Annotated[int, Query(ge=1, le=9999)], month: Annotated[int, Query(ge=1, le=12)]) -> History:
    username = monitored_account()
    url = require_setting("SUPABASE_URL")
    key = require_setting("SUPABASE_SERVICE_ROLE_KEY")
    try:
        client = history_client(url, key)
        totals = database.get_total_usage_history(year, month, username, client=client)
        models_by_day = defaultdict(list)
        if totals:
            known_dates = {day for day, _ in totals}
            for day, model, credits in database.get_model_usage_history(year, month, username, client=client):
                if day in known_dates:
                    models_by_day[day].append(BilledModel(name=model, billed_credits=credits))
        return History(year=year, month=month, days=[
            DailyUsage(record_date=day, billed_credits=credits, models=models_by_day[day]) for day, credits in totals
        ])
    except Exception as error:
        logger.warning("Supabase history unavailable (%s)", type(error).__name__)
        raise HTTPException(502, "Usage history is unavailable") from None

if FRONTEND_DIR.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIR), name="assets")
    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(FRONTEND_DIR / "index.html")
    @app.get("/manifest.webmanifest", include_in_schema=False)
    def manifest():
        return FileResponse(FRONTEND_DIR / "manifest.webmanifest", media_type="application/manifest+json")
    @app.get("/service-worker.js", include_in_schema=False)
    def service_worker():
        return FileResponse(FRONTEND_DIR / "service-worker.js", media_type="application/javascript")
