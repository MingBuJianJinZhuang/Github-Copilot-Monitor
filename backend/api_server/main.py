from __future__ import annotations
import asyncio
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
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
from api_client import fetch_daily_usage_backfill, get_copilot_data
from core_logic import build_desktop_payload
from .schemas import (
    BackfillResult, BilledModel, CurrentUsage, DailyUsage, Health, History, ModelUsage, Quota,
    RefreshStatus,
)
from .security import (
    CSRF_COOKIE, SESSION_COOKIE, SESSION_TTL_SECONDS, create_session,
    issue_csrf, login_allowed, monitored_account, record_login_failure,
    require_session, require_setting, revoke_session, validate_csrf,
    _password_matches, session_is_valid,
)

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
_refresh_lock = Lock()
_backfill_lock = Lock()
FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    try:
        return max(minimum, int(os.environ.get(name, str(default))))
    except (TypeError, ValueError):
        logger.warning("Invalid %s; using default %s", name, default)
        return default


AUTO_REFRESH_ENABLED = os.environ.get("AUTO_REFRESH_ENABLED", "true").lower() in {"1", "true", "yes", "on"}
AUTO_REFRESH_INTERVAL_MINUTES = _env_int("AUTO_REFRESH_INTERVAL_MINUTES", 60, 5)
AUTO_REFRESH_STARTUP_DELAY_SECONDS = _env_int("AUTO_REFRESH_STARTUP_DELAY_SECONDS", 60, 5)
_refresh_status_lock = Lock()
_refresh_status = RefreshStatus(auto_enabled=AUTO_REFRESH_ENABLED)


def _set_refresh_status(**changes: object) -> None:
    global _refresh_status
    with _refresh_status_lock:
        _refresh_status = _refresh_status.model_copy(update=changes)


class RefreshInProgressError(RuntimeError):
    pass


class GitHubRefreshError(RuntimeError):
    pass


class HistorySaveError(RuntimeError):
    pass


async def _auto_refresh_loop() -> None:
    delay = AUTO_REFRESH_STARTUP_DELAY_SECONDS
    while True:
        _set_refresh_status(next_refresh_at=datetime.now(timezone.utc) + timedelta(seconds=delay))
        await asyncio.sleep(delay)
        _set_refresh_status(next_refresh_at=None)
        try:
            await asyncio.to_thread(_refresh_usage_snapshot)
            logging.getLogger("uvicorn.error").info("Scheduled Copilot usage refresh completed")
        except RefreshInProgressError:
            logger.info("Scheduled refresh skipped because another refresh is running")
        except GitHubRefreshError:
            logger.warning("Scheduled GitHub refresh failed")
        except HistorySaveError:
            logger.warning("Scheduled refresh collected data but could not save history")
        except Exception as error:
            logger.warning("Scheduled refresh failed (%s)", type(error).__name__)
        delay = AUTO_REFRESH_INTERVAL_MINUTES * 60


@asynccontextmanager
async def lifespan(_: FastAPI):
    task = None
    if AUTO_REFRESH_ENABLED:
        logging.getLogger("uvicorn.error").info(
            "Automatic refresh enabled: startup delay %s seconds, interval %s minutes",
            AUTO_REFRESH_STARTUP_DELAY_SECONDS, AUTO_REFRESH_INTERVAL_MINUTES,
        )
        task = asyncio.create_task(_auto_refresh_loop())
    else:
        logging.getLogger("uvicorn.error").info("Automatic refresh disabled")
    try:
        yield
    finally:
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            _set_refresh_status(next_refresh_at=None)


app = FastAPI(title="Copilot Monitor API", version="0.3.0", lifespan=lifespan)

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
            ModelUsage(
                name=name,
                billed_credits=stats["gross_quantity"],
                percentage=stats["percentage"],
                token_counts=stats.get("token_counts"),
            )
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
        quota, models, total = get_copilot_data(username, token, now.date(), include_tokens=True)
        return _current_usage(quota, models, total, now)
    except Exception as error:
        logger.warning("GitHub usage unavailable (%s)", type(error).__name__)
        raise HTTPException(502, "GitHub usage is unavailable") from None


def _refresh_usage_snapshot() -> CurrentUsage:
    """Collect live Copilot usage and atomically persist today's snapshot."""
    if not _refresh_lock.acquire(blocking=False):
        raise RefreshInProgressError()
    try:
        _set_refresh_status(last_attempt_at=datetime.now(timezone.utc), result="running")
        username = monitored_account()
        token = require_setting("COPILOT_GITHUB_TOKEN")
        now = datetime.now().astimezone()
        try:
            quota, models, total = get_copilot_data(
                username, token, now.date(), include_tokens=True
            )
        except Exception as error:
            logger.warning("GitHub refresh failed (%s)", type(error).__name__)
            raise GitHubRefreshError() from None

        model_usage = {name: stats["gross_quantity"] for name, stats in models.items()}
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
            raise HistorySaveError() from None
        usage_snapshot = _current_usage(quota, models, total, now)
    except Exception:
        _set_refresh_status(result="error")
        raise
    else:
        _set_refresh_status(last_success_at=datetime.now(timezone.utc), result="success")
        return usage_snapshot
    finally:
        _refresh_lock.release()


@app.get("/api/refresh/status", response_model=RefreshStatus, dependencies=[Depends(require_session)])
def refresh_status() -> RefreshStatus:
    with _refresh_status_lock:
        return _refresh_status


@app.post("/api/refresh", response_model=CurrentUsage)
def refresh(
    request: Request,
    _: Annotated[None, Depends(require_session)],
) -> CurrentUsage:
    """Force a fresh GitHub collection and persist the daily snapshot to Supabase."""
    validate_csrf(request)
    try:
        return _refresh_usage_snapshot()
    except RefreshInProgressError:
        raise HTTPException(409, "A data refresh is already running. Please wait.") from None
    except GitHubRefreshError:
        raise HTTPException(502, "GitHub data refresh failed") from None
    except HistorySaveError:
        raise HTTPException(503, "Data was collected but could not be saved to history") from None


@lru_cache(maxsize=1)
def history_client(url: str, key: str) -> Client:
    return create_client(url, key)


@app.post("/api/history/backfill", response_model=BackfillResult)
def history_backfill(
    request: Request,
    _: Annotated[None, Depends(require_session)],
) -> BackfillResult:
    """Rebuild missing billing snapshots from the start of the month through yesterday."""
    validate_csrf(request)
    if not _backfill_lock.acquire(blocking=False):
        raise HTTPException(409, "A history backfill is already running. Please wait.")
    try:
        today = date.today()
        days = list(range(1, today.day))
        if not days:
            return BackfillResult(days_checked=0, days_saved=0)

        username = monitored_account()
        token = require_setting("COPILOT_GITHUB_TOKEN")
        url = require_setting("SUPABASE_URL")
        key = require_setting("SUPABASE_SERVICE_ROLE_KEY")
        try:
            daily_results = fetch_daily_usage_backfill(username, today.year, today.month, token, days)
        except Exception as error:
            logger.warning("GitHub history backfill failed (%s)", type(error).__name__)
            raise HTTPException(502, "GitHub history backfill failed") from None

        expected_dates = {today.replace(day=day).isoformat() for day in days}
        if daily_results.keys() != expected_dates:
            raise HTTPException(502, "GitHub billing history is incomplete")

        try:
            client = history_client(url, key)
            count = database.backfill_history(daily_results, username, client=client)
            return BackfillResult(days_checked=len(days), days_saved=count)
        except Exception as error:
            logger.warning("Saving history backfill failed (%s)", type(error).__name__)
            raise HTTPException(503, "Backfilled billing data could not be saved") from None
    finally:
        _backfill_lock.release()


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
