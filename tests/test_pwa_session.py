import os
from pathlib import Path
import sys
import tempfile
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from api_server.main import app
from api_server import security
from api_server.security import hash_password

PASSWORD = "test-password-long-enough"
BASE_ENV = {
    "COPILOT_GITHUB_USERNAME": "test-user",
    "COPILOT_GITHUB_TOKEN": "dummy-github-token",
    "SUPABASE_URL": "https://example.invalid",
    "SUPABASE_SERVICE_ROLE_KEY": "dummy-supabase-key",
    "COPILOT_MONITOR_PASSWORD_HASH": hash_password(PASSWORD),
    "SESSION_SIGNING_SECRET": "unit-test-signing-secret-that-is-long-enough",
    "SESSION_COOKIE_SECURE": "false",
}

class SessionAuthTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        security._LOGIN_ATTEMPTS.clear()
        env = BASE_ENV | {"SESSION_DB_PATH": str(Path(self.temp.name) / "sessions.sqlite3")}
        self.patch_env = patch.dict(os.environ, env, clear=True)
        self.patch_env.start()
        self.addCleanup(self.patch_env.stop)
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ))

    async def csrf(self):
        response = await self.client.get("/api/auth/csrf")
        self.assertEqual(response.status_code, 200)
        return response.json()["csrf_token"]

    async def login(self):
        token = await self.csrf()
        response = await self.client.post("/api/auth/login",
            json={"password": PASSWORD}, headers={"X-CSRF-Token": token})
        self.assertEqual(response.status_code, 200, response.text)
        return response

    async def test_health_and_static_frontend(self):
        self.assertEqual((await self.client.get("/api/health")).status_code, 200)
        page = await self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Copilot Monitor", page.text)
        self.assertEqual((await self.client.get("/manifest.webmanifest")).status_code, 200)

    async def test_csrf_required_for_login(self):
        response = await self.client.post("/api/auth/login", json={"password": PASSWORD})
        self.assertEqual(response.status_code, 403)

    async def test_login_sets_http_only_session_cookie(self):
        response = await self.login()
        cookie = next(value for value in response.headers.get_list("set-cookie") if "copilot_monitor_session=" in value)
        self.assertIn("httponly", cookie.lower())
        self.assertIn("samesite=lax", cookie.lower())
        me = await self.client.get("/api/auth/me")
        self.assertTrue(me.json()["authenticated"])

    async def test_wrong_password_rejected(self):
        token = await self.csrf()
        response = await self.client.post("/api/auth/login",
            json={"password": "wrong-password-123"}, headers={"X-CSRF-Token": token})
        self.assertEqual(response.status_code, 401)

    async def test_private_data_requires_session(self):
        self.assertEqual((await self.client.get("/api/usage")).status_code, 401)
        self.assertEqual((await self.client.get("/api/history?year=2026&month=12")).status_code, 401)

    async def test_logout_revokes_session(self):
        await self.login()
        token = await self.csrf()
        response = await self.client.post("/api/auth/logout", json={}, headers={"X-CSRF-Token": token})
        self.assertEqual(response.status_code, 200)
        self.assertFalse((await self.client.get("/api/auth/me")).json()["authenticated"])
        self.assertEqual((await self.client.get("/api/usage")).status_code, 401)

    async def test_expired_session_is_rejected(self):
        await self.login()
        session_id = self.client.cookies.get(security.SESSION_COOKIE)
        with security._connect() as connection:
            connection.execute(
                "UPDATE web_sessions SET expires_at = 0 WHERE session_id = ?",
                (session_id,),
            )
        me = await self.client.get("/api/auth/me")
        self.assertFalse(me.json()["authenticated"])
        self.assertEqual((await self.client.get("/api/usage")).status_code, 401)

    async def test_csrf_rejects_foreign_origin(self):
        token = await self.csrf()
        response = await self.client.post("/api/auth/login", json={"password": PASSWORD},
            headers={"X-CSRF-Token": token, "Origin": "https://attacker.example"})
        self.assertEqual(response.status_code, 403)

    async def test_bearer_key_does_not_bypass_session(self):
        response = await self.client.get("/api/usage", headers={"Authorization": "Bearer " + ("x" * 40)})
        self.assertEqual(response.status_code, 401)
