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
from api_server import security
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
        models = {"test-model": {"gross_quantity": 42, "percentage": 100}}
        with patch("api_server.main.get_copilot_data", return_value=(quota, models, 42)) as github:
            response = await self.client.get("/api/usage?username=another-account")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["quota"]["used_percentage"], 8.5)
        self.assertEqual(data["quota"]["used_credits"], 17)
        self.assertEqual(data["billed_credits"], 42)
        self.assertEqual(data["models"], [{"name": "test-model", "billed_credits": 42, "percentage": 100}])
        self.assertTrue(data["updated_at"])
        self.assertEqual(github.call_args.args[:2], ("test-user", ENV["COPILOT_GITHUB_TOKEN"]))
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
