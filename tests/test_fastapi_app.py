from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from car_manager import app as domain
from car_manager.fastapi_app import app


class FastApiContractTest(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(__file__).resolve().parent
        self.db_path = root / ".runtime_fastapi_test.sqlite3"
        self.upload_dir = root / ".runtime_fastapi_uploads"
        self.cleanup_runtime()
        self.db_patch = mock.patch.object(domain, "DB_PATH", self.db_path)
        self.upload_patch = mock.patch.object(domain, "UPLOAD_DIR", self.upload_dir)
        self.db_patch.start()
        self.upload_patch.start()
        domain.LOGIN_ATTEMPTS.clear()
        self.client_context = TestClient(app)
        self.client = self.client_context.__enter__()

    def tearDown(self) -> None:
        self.client_context.__exit__(None, None, None)
        self.upload_patch.stop()
        self.db_patch.stop()
        self.cleanup_runtime()

    def cleanup_runtime(self) -> None:
        for suffix in ("", "-journal", "-wal", "-shm"):
            Path(str(self.db_path) + suffix).unlink(missing_ok=True)
        if self.upload_dir.exists():
            for path in self.upload_dir.iterdir():
                path.unlink(missing_ok=True)
            self.upload_dir.rmdir()

    def test_health_and_vue_shell(self) -> None:
        ready = self.client.get("/health/ready")
        self.assertEqual(ready.status_code, 200)
        self.assertEqual(ready.json()["database"], "ok")
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn('<div id="app"></div>', page.text)
        unknown = self.client.get("/api/not-found")
        self.assertEqual(unknown.status_code, 404)
        self.assertEqual(unknown.json(), {"error": "接口不存在"})

    def test_admin_login_and_openapi(self) -> None:
        self.assertEqual(self.client.get("/api/cars").status_code, 401)
        login = self.client.post("/api/login", json={"username": "admin", "password": "admin123456"})
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.json()["role"], "admin")
        self.assertTrue(self.client.get("/api/session").json()["authenticated"])
        self.assertEqual(self.client.get("/api/dashboard").status_code, 200)
        schema = self.client.get("/api/openapi.json")
        self.assertEqual(schema.status_code, 200)
        self.assertIn("/api/agent/conversations/{conversation_id}/messages", schema.json()["paths"])

    def test_operator_role_boundary_and_projection(self) -> None:
        self.assertEqual(
            self.client.post("/api/login", json={"username": "admin", "password": "admin123456"}).status_code,
            200,
        )
        created = self.client.post(
            "/api/cars",
            json={
                "brand": "丰田",
                "model": "凯美瑞",
                "purchase_date": "2026-01-01",
                "purchase_price": 120000,
                "expected_price": 145000,
                "status": "在售",
            },
        )
        self.assertEqual(created.status_code, 201)
        with domain.connect_db() as conn:
            domain.create_user(
                conn,
                {"username": "sales_test", "password": "SalesTest2026!", "role": "operator"},
                "admin",
            )
        self.client.delete("/api/session")
        self.assertEqual(
            self.client.post(
                "/api/login", json={"username": "sales_test", "password": "SalesTest2026!"}
            ).status_code,
            200,
        )
        self.assertEqual(self.client.get("/api/dashboard").status_code, 403)
        self.assertEqual(self.client.get("/api/costs").status_code, 403)
        cars = self.client.get("/api/cars")
        self.assertEqual(cars.status_code, 200)
        self.assertNotIn("total_cost", cars.json()["items"][0])
        self.assertEqual(self.client.get("/api/agent/status").status_code, 200)


if __name__ == "__main__":
    unittest.main()
