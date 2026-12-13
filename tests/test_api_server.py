import asyncio
from datetime import date
import os
from pathlib import Path
import sys
import tempfile
from unittest import IsolatedAsyncioTestCase
from unittest.mock import MagicMock, patch

import httpx
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import database
from api_server.main import app
from api_server import main as server, security
from api_server.schemas import RefreshStatus
from api_server.security import hash_password
from core_logic import empty_quota_info


PASSWORD = "test-password-for-session"
ENV = {
    "COPILOT_GITHUB_USERNAME": "Test-User",
    "COPILOT_GITHUB_TOKEN": "test-github-token",
    "SUPABASE_URL": "https://example.invalid",
    "SUPABASE_SERVICE_ROLE_KEY": "test-database-key",
    "COPILOT_MONITOR_PASSWORD_HASH": hash_password(PASSWORD, iterations=100_000),
    "SESSION_SIGNING_SECRET": "test-session-signing-secret-at-least-32-bytes",
    "SESSION_COOKIE_SECURE": "false",
    "SESSION_TTL_SECONDS": "3600",
}


class ApiServerTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.enterContext(patch.dict(os.environ, ENV | {
            "SESSION_DB_PATH": str(Path(self.tempdir.name) / "sessions.sqlite3")
        }, clear=True))
        security._LOGIN_ATTEMPTS.clear()
        self.client = await self.enterAsyncContext(
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        )

    async def csrf_token(self):
        response = await self.client.get("/api/auth/csrf")
        self.assertEqual(response.status_code, 200)
        return response.json()["csrf_token"]

    async def login(self):
        csrf = await self.csrf_token()
        response = await self.client.post(
            "/api/auth/login",
            json={"password": PASSWORD},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(self.client.cookies.get(security.SESSION_COOKIE))
        return response

    async def test_health_docs_and_auth_routes(self):
        with patch.dict(os.environ, {}, clear=True):
            health = await self.client.get("/api/health")
            self.assertEqual(health.json(), {"status": "ok", "service": "copilot-monitor"})
            self.assertEqual((await self.client.get("/docs")).status_code, 200)
            spec = (await self.client.get("/openapi.json")).json()
        self.assertTrue({"/api/auth/csrf", "/api/auth/login", "/api/auth/me",
                         "/api/auth/logout", "/api/usage", "/api/history",
                         "/api/refresh"}.issubset(spec["paths"]))

    async def test_private_routes_require_session(self):
        with patch("api_server.main.get_copilot_data") as github, patch(
            "api_server.main.history_client"
        ) as supabase:
            usage = await self.client.get("/api/usage")
            history = await self.client.get("/api/history?year=2026&month=12")
        self.assertEqual(usage.status_code, 401)
        self.assertEqual(history.status_code, 401)
        self.assertEqual(usage.headers["Cache-Control"], "no-store")
        github.assert_not_called()
        supabase.assert_not_called()

    async def test_login_requires_csrf_and_sets_httponly_cookie(self):
        rejected = await self.client.post("/api/auth/login", json={"password": PASSWORD})
        self.assertEqual(rejected.status_code, 403)
        csrf = await self.csrf_token()
        response = await self.client.post(
            "/api/auth/login", json={"password": PASSWORD},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(response.status_code, 200)
        cookie = response.headers["set-cookie"].lower()
        self.assertIn("httponly", cookie)
        self.assertIn("samesite=lax", cookie)
        self.assertTrue(self.client.cookies.get(security.SESSION_COOKIE))
        self.assertTrue((await self.client.get("/api/auth/me")).json()["authenticated"])

    async def test_wrong_password_is_rejected_and_rate_limited(self):
        csrf = await self.csrf_token()
        for _ in range(8):
            response = await self.client.post(
                "/api/auth/login", json={"password": "wrong-password"},
                headers={"X-CSRF-Token": csrf},
            )
            self.assertEqual(response.status_code, 401)
        blocked = await self.client.post(
            "/api/auth/login", json={"password": PASSWORD},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(blocked.status_code, 429)

    async def test_logout_revokes_session_and_requires_csrf(self):
        await self.login()
        rejected = await self.client.post("/api/auth/logout", json={})
        self.assertEqual(rejected.status_code, 403)
        csrf = await self.csrf_token()
        response = await self.client.post(
            "/api/auth/logout", json={}, headers={"X-CSRF-Token": csrf}
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse((await self.client.get("/api/auth/me")).json()["authenticated"])
        self.assertEqual((await self.client.get("/api/usage")).status_code, 401)

    async def test_usage_keeps_quota_and_billing_separate(self):
        await self.login()
        quota = empty_quota_info() | {
            "included_credits": 200, "remaining_credits": 183, "used_credits": 17,
        }
        models = {"test-model": {"gross_quantity": 42, "percentage": 100, "token_counts": {"tokenInput": 1200, "tokenOutput": 300}}}
        with patch("api_server.main.get_copilot_data", return_value=(quota, models, 42)) as github:
            response = await self.client.get("/api/usage?username=another-account")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["quota"]["used_percentage"], 8.5)
        self.assertEqual(data["quota"]["used_credits"], 17)
        self.assertEqual(data["billed_credits"], 42)
        self.assertEqual(data["models"], [{
            "name": "test-model", "billed_credits": 42, "percentage": 100,
            "token_counts": {"tokenInput": 1200, "tokenOutput": 300},
        }])
        self.assertTrue(data["updated_at"])
        self.assertEqual(github.call_args.args[:2], ("test-user", ENV["COPILOT_GITHUB_TOKEN"]))
        self.assertTrue(github.call_args.kwargs["include_tokens"])
        self.assertNotIn(ENV["COPILOT_GITHUB_TOKEN"], response.text)

    async def test_refresh_collects_and_persists_latest_snapshot(self):
        await self.login()
        csrf = await self.csrf_token()
        quota = empty_quota_info() | {
            "included_credits": 200, "remaining_credits": 183, "used_credits": 17,
        }
        models = {"test-model": {"gross_quantity": 42, "percentage": 100}}
        db = object()
        with (
            patch("api_server.main.get_copilot_data", return_value=(quota, models, 42)) as github,
            patch("api_server.main.history_client", return_value=db),
            patch("api_server.main.database.save_daily_usage") as save,
        ):
            response = await self.client.post(
                "/api/refresh", json={}, headers={"X-CSRF-Token": csrf}
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["billed_credits"], 42)
        github.assert_called_once()
        save.assert_called_once()
        args, kwargs = save.call_args
        self.assertEqual(args[0], "test-user")
        self.assertEqual(args[2], quota)
        self.assertEqual(args[3], 42)
        self.assertEqual(args[4], {"test-model": 42})
        self.assertIs(kwargs["client"], db)

    async def test_refresh_status_tracks_outcomes_and_ignores_busy_attempts(self):
        initial = RefreshStatus(auto_enabled=True)
        with patch.object(server, "_refresh_status", initial):
            unauthorized = await self.client.get("/api/refresh/status")
            self.assertEqual(unauthorized.status_code, 401)
            await self.login()
            csrf = await self.csrf_token()
            headers = {"X-CSRF-Token": csrf}
            initial_response = await self.client.get("/api/refresh/status")
            self.assertEqual(initial_response.headers["Cache-Control"], "no-store")
            self.assertEqual(initial_response.json(), initial.model_dump())

            def collect(*args, **kwargs):
                running = server.refresh_status()
                self.assertEqual(running.result, "running")
                self.assertIsNotNone(running.last_attempt_at)
                return None, {}, 0

            with (
                patch.object(server, "get_copilot_data", side_effect=collect),
                patch.object(server, "history_client", return_value=object()),
                patch.object(database, "save_daily_usage"),
            ):
                self.assertEqual((await self.client.post("/api/refresh", headers=headers)).status_code, 200)
            successful = (await self.client.get("/api/refresh/status")).json()
            self.assertEqual(successful["result"], "success")
            self.assertIsNotNone(successful["last_success_at"])

            with patch.object(server, "get_copilot_data", side_effect=requests.ConnectionError("private diagnostic")):
                self.assertEqual((await self.client.post("/api/refresh", headers=headers)).status_code, 502)
            failed = (await self.client.get("/api/refresh/status")).json()
            self.assertEqual(failed["result"], "error")
            self.assertEqual(failed["last_success_at"], successful["last_success_at"])

            with server._refresh_lock:
                self.assertEqual((await self.client.post("/api/refresh", headers=headers)).status_code, 409)
            self.assertEqual((await self.client.get("/api/refresh/status")).json(), failed)

    async def test_scheduled_refresh_failure_reports_next_attempt(self):
        states = []

        async def sleep(delay):
            states.append((delay, server.refresh_status()))
            if len(states) == 2:
                raise asyncio.CancelledError

        with (
            patch.object(server, "_refresh_status", RefreshStatus(auto_enabled=True)),
            patch.object(server.asyncio, "sleep", side_effect=sleep),
            patch.object(server, "get_copilot_data", side_effect=requests.ConnectionError("private diagnostic")),
            self.assertRaises(asyncio.CancelledError),
        ):
            await server._auto_refresh_loop()

        self.assertEqual(states[0][0], server.AUTO_REFRESH_STARTUP_DELAY_SECONDS)
        self.assertEqual(states[0][1].result, "never")
        self.assertIsNotNone(states[0][1].next_refresh_at)
        self.assertEqual(states[1][0], server.AUTO_REFRESH_INTERVAL_MINUTES * 60)
        self.assertEqual(states[1][1].result, "error")
        self.assertGreater(states[1][1].next_refresh_at, states[1][1].last_attempt_at)

    async def test_refresh_requires_session_and_csrf(self):
        unauthorized = await self.client.post("/api/refresh", json={})
        self.assertEqual(unauthorized.status_code, 401)
        await self.login()
        rejected = await self.client.post("/api/refresh", json={})
        self.assertEqual(rejected.status_code, 403)

    async def test_refresh_github_failure_does_not_write_history(self):
        await self.login()
        csrf = await self.csrf_token()
        with (
            patch("api_server.main.get_copilot_data", side_effect=requests.ConnectionError("private diagnostic")),
            patch("api_server.main.database.save_daily_usage") as save,
        ):
            response = await self.client.post(
                "/api/refresh", json={}, headers={"X-CSRF-Token": csrf}
            )
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("private diagnostic", response.text)
        save.assert_not_called()

    async def test_refresh_database_failure_is_not_reported_as_success(self):
        await self.login()
        csrf = await self.csrf_token()
        with (
            patch("api_server.main.get_copilot_data", return_value=(None, {}, 0)),
            patch("api_server.main.history_client", return_value=object()),
            patch("api_server.main.database.save_daily_usage", side_effect=RuntimeError("db")),
        ):
            response = await self.client.post(
                "/api/refresh", json={}, headers={"X-CSRF-Token": csrf}
            )
        self.assertEqual(response.status_code, 503)

    async def test_refresh_rejects_parallel_refresh(self):
        await self.login()
        csrf = await self.csrf_token()
        from api_server.main import _refresh_lock
        self.assertTrue(_refresh_lock.acquire(blocking=False))
        try:
            response = await self.client.post(
                "/api/refresh", json={}, headers={"X-CSRF-Token": csrf}
            )
        finally:
            _refresh_lock.release()
        self.assertEqual(response.status_code, 409)

    async def test_backfill_requires_session_and_csrf(self):
        with patch.object(server, "fetch_daily_usage_backfill") as fetch:
            response = await self.client.post("/api/history/backfill")
            self.assertEqual(response.status_code, 401)
            await self.login()
            response = await self.client.post("/api/history/backfill")
            self.assertEqual(response.status_code, 403)
        fetch.assert_not_called()

    async def test_backfill_accumulates_only_completed_days_in_one_rpc(self):
        await self.login()
        headers = {"X-CSRF-Token": await self.csrf_token()}
        daily = {
            "2026-12-01": {"total": 12.5, "models": {"model": 12.5}},
            "2026-12-02": {"total": 0, "models": {}},
        }
        db = MagicMock()
        db.rpc.return_value.execute.return_value.data = 2
        with (
            patch.object(server, "date") as calendar,
            patch.object(server, "fetch_daily_usage_backfill", return_value=daily) as fetch,
            patch.object(server, "history_client", return_value=db),
        ):
            calendar.today.return_value = date(2026, 12, 3)
            response = await self.client.post("/api/history/backfill", headers=headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.json(), {"days_checked": 2, "days_saved": 2})
        fetch.assert_called_once_with("test-user", 2026, 12, ENV["COPILOT_GITHUB_TOKEN"], [1, 2])
        db.rpc.assert_called_once_with("save_copilot_usage", {
            "p_username": "test-user",
            "p_snapshots": [
                {"record_date": "2026-12-01", "billed_credits": 12.5, "models": {"model": 12.5}},
                {"record_date": "2026-12-02", "billed_credits": 12.5, "models": {"model": 12.5}},
            ],
        })

    async def test_backfill_rejects_wrong_dates_without_writing_any_snapshot(self):
        await self.login()
        headers = {"X-CSRF-Token": await self.csrf_token()}
        daily = {"2026-12-01": {}, "2026-12-03": {}}
        with (
            patch.object(server, "date") as calendar,
            patch.object(server, "fetch_daily_usage_backfill", return_value=daily),
            patch.object(server, "history_client") as connect,
        ):
            calendar.today.return_value = date(2026, 12, 3)
            response = await self.client.post("/api/history/backfill", headers=headers)
        self.assertEqual(response.status_code, 502)
        connect.assert_not_called()

    async def test_backfill_has_no_work_on_first_day_and_rejects_parallel_runs(self):
        await self.login()
        headers = {"X-CSRF-Token": await self.csrf_token()}
        with (
            patch.object(server, "date") as calendar,
            patch.object(server, "fetch_daily_usage_backfill") as fetch,
            patch.object(server, "history_client") as connect,
        ):
            calendar.today.return_value = date(2026, 12, 1)
            response = await self.client.post("/api/history/backfill", headers=headers)
            with server._backfill_lock:
                busy = await self.client.post("/api/history/backfill", headers=headers)
        self.assertEqual(response.json(), {"days_checked": 0, "days_saved": 0})
        self.assertEqual(busy.status_code, 409)
        fetch.assert_not_called()
        connect.assert_not_called()

    async def test_backfill_database_failure_is_sanitized(self):
        await self.login()
        headers = {"X-CSRF-Token": await self.csrf_token()}
        with (
            patch.object(server, "date") as calendar,
            patch.object(server, "fetch_daily_usage_backfill", return_value={"2026-12-01": {}}),
            patch.object(server, "history_client", side_effect=RuntimeError("private diagnostic")),
        ):
            calendar.today.return_value = date(2026, 12, 2)
            response = await self.client.post("/api/history/backfill", headers=headers)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private diagnostic", response.text)

    async def test_missing_quota_does_not_hide_available_billing(self):
        await self.login()
        with patch("api_server.main.get_copilot_data", return_value=(None, {}, 0)):
            response = await self.client.get("/api/usage")
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["quota"])
        self.assertEqual(response.json()["models"], [])

    async def test_failed_upstreams_do_not_disclose_details(self):
        await self.login()
        diagnostics = "upstream diagnostic containing dummy private fields"
        with patch("api_server.main.get_copilot_data", side_effect=requests.ConnectionError(diagnostics)), patch(
            "api_server.main.history_client", side_effect=RuntimeError(diagnostics)
        ), self.assertLogs("api_server.main", level="WARNING") as logged:
            usage = await self.client.get("/api/usage")
            history = await self.client.get("/api/history?year=2026&month=12")
        for response in (usage, history):
            self.assertEqual(response.status_code, 502)
            self.assertNotIn(diagnostics, response.text)
        self.assertNotIn(diagnostics, "\\n".join(logged.output))

    async def test_history_groups_models_only_for_migrated_dates(self):
        await self.login()
        db = object()
        with patch("api_server.main.history_client", return_value=db), patch(
            "database.get_total_usage_history", return_value=[("2024-02-29", 12.5)]
        ) as total, patch(
            "database.get_model_usage_history",
            return_value=[("2024-02-29", "model", 12.5), ("2024-02-28", "legacy", 10)],
        ) as models:
            response = await self.client.get("/api/history?year=2024&month=2")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["days"], [{
            "record_date": "2024-02-29",
            "billed_credits": 12.5,
            "models": [{"name": "model", "billed_credits": 12.5}],
        }])
        total.assert_called_once_with(2024, 2, "test-user", client=db)
        models.assert_called_once_with(2024, 2, "test-user", client=db)

    async def test_invalid_month_and_empty_history(self):
        await self.login()
        with patch("api_server.main.history_client"), patch(
            "database.get_total_usage_history", return_value=[]
        ) as totals, patch("database.get_model_usage_history") as models:
            invalid = await self.client.get("/api/history?year=2026&month=13")
            missing = await self.client.get("/api/history")
            empty = await self.client.get("/api/history?year=2026&month=12")
        self.assertEqual(invalid.status_code, 422)
        self.assertEqual(missing.status_code, 422)
        self.assertEqual(empty.json(), {"year": 2026, "month": 12, "days": []})
        self.assertEqual(totals.call_count, 1)
        models.assert_not_called()

    async def asyncTearDown(self):
        self.tempdir.cleanup()
