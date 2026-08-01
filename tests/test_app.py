import unittest
import hashlib
from pathlib import Path

from car_manager import app


class AppBusinessFlowTest(unittest.TestCase):
    def setUp(self):
        self.original_db_path = app.DB_PATH
        self.test_db_path = Path(__file__).resolve().parent / ".runtime_app_test.sqlite3"
        self.cleanup_test_database()
        app.DB_PATH = self.test_db_path
        app.init_db()

    def tearDown(self):
        app.DB_PATH = self.original_db_path
        self.cleanup_test_database()

    def cleanup_test_database(self):
        for suffix in ("", "-journal", "-wal", "-shm"):
            path = Path(str(self.test_db_path) + suffix)
            path.unlink(missing_ok=True)

    def make_car(self, **overrides):
        payload = {
            "brand": "丰田",
            "model": "凯美瑞",
            "purchase_date": "2026-01-01",
            "purchase_price": 85000,
            "expected_price": 100000,
            "current_price": 99000,
            "status": "在售",
            "condition_level": "A",
            "mileage": 50000,
            "license_year": 2022,
        }
        payload.update(overrides)
        with app.connect_db() as conn:
            return app.create_car(conn, payload, "tester")

    def test_schema_defaults_and_roles(self):
        with app.connect_db() as conn:
            settings = app.get_settings(conn)
            self.assertEqual(settings["inventory_warning_days"], 60)
            self.assertEqual(settings["inventory_critical_days"], 90)
            self.assertEqual(settings["target_profit_rate"], 0.10)
            self.assertEqual(settings["minimum_profit_rate"], 0.07)
            self.assertEqual(settings["max_purchase_budget"], 0)
            self.assertEqual(len(app.list_users(conn)), 1)
        with self.assertRaises(PermissionError):
            app.require_permission({"role": "viewer"}, "write")

    def test_role_modules_separate_sales_work_from_financial_reporting(self):
        salesperson = {"role": "operator", "username": "sales_demo"}
        boss = {"role": "admin", "username": "admin"}

        self.assertEqual(app.ROLE_LABELS["admin"], "老板")
        self.assertEqual(app.ROLE_LABELS["operator"], "销售员")
        self.assertEqual(app.ROLE_DEFAULT_VIEWS["operator"], "workbench")
        self.assertTrue(app.has_module(salesperson, "cars"))
        self.assertTrue(app.has_module(salesperson, "inventory"))
        self.assertTrue(app.has_module(salesperson, "agent"))
        self.assertFalse(app.has_module(salesperson, "dashboard"))
        self.assertFalse(app.has_module(salesperson, "sales"))
        self.assertFalse(app.has_module(salesperson, "stats"))
        self.assertNotIn("export", app.ROLE_PERMISSIONS["operator"])
        self.assertTrue(app.has_module(boss, "stats"))
        with self.assertRaises(PermissionError):
            app.require_module(salesperson, "stats")

    def test_request_module_routes_cover_sensitive_endpoints(self):
        self.assertEqual(app.request_module("/api/dashboard"), "dashboard")
        self.assertEqual(app.request_module("/api/cars/12"), "cars")
        self.assertEqual(app.request_module("/api/cars/12/costs"), "costs")
        self.assertEqual(app.request_module("/api/inventory/12"), "inventory")
        self.assertEqual(app.request_module("/api/sales"), "sales")
        self.assertEqual(app.request_module("/api/stats/monthly"), "stats")
        self.assertEqual(app.request_module("/api/predictions/candidate"), "agent")
        self.assertEqual(app.request_module("/api/agent/conversations"), "agent")
        self.assertEqual(app.request_module("/api/export/backup"), "system")
        self.assertIsNone(app.request_module("/api/account/password"))
        self.assertEqual(app.UNSCOPED_AUTHENTICATED_ROUTES, {"/api/meta", "/api/account/password"})

    def test_salesperson_vehicle_projection_removes_financial_results(self):
        car = self.make_car()
        with app.connect_db() as conn:
            full = app.get_car(conn, car["id"])
        projected = app.project_car_for_user(full, {"role": "operator"})
        self.assertEqual(projected["purchase_price"], 85000.0)
        self.assertEqual(projected["current_price"], 99000.0)
        for field in ("total_cost", "sale_price", "net_profit", "profit_rate", "customer_phone"):
            self.assertNotIn(field, projected)

        summary = app.project_inventory_summary_for_user(
            {
                "inventory_count": 3,
                "warning_count": 1,
                "critical_count": 0,
                "purchase_cost": 240000,
                "listing_value": 300000,
                "book_margin": 40000,
            },
            {"role": "operator"},
        )
        self.assertEqual(summary, {"inventory_count": 3, "warning_count": 1, "critical_count": 0})

    def test_agent_pricing_settings_validation(self):
        with app.connect_db() as conn:
            settings = app.update_settings(
                conn,
                {
                    "inventory_warning_days": 55,
                    "inventory_critical_days": 95,
                    "daily_capital_rate": 0.0003,
                    "target_profit_rate": 0.12,
                    "minimum_profit_rate": 0.08,
                    "max_purchase_budget": 150000,
                },
            )
            self.assertEqual(settings["target_profit_rate"], 0.12)
            self.assertEqual(settings["minimum_profit_rate"], 0.08)
            self.assertEqual(settings["max_purchase_budget"], 150000)
            with self.assertRaisesRegex(ValueError, "利润率"):
                app.update_settings(
                    conn,
                    {
                        **settings,
                        "target_profit_rate": 0.05,
                        "minimum_profit_rate": 0.08,
                    },
                )

    def test_pbkdf2_fallback_matches_standard_backend(self):
        password = b"test-password"
        salt = b"0123456789abcdef"
        expected = hashlib.pbkdf2_hmac("sha256", password, salt, 100)
        original = hashlib.pbkdf2_hmac
        try:
            del hashlib.pbkdf2_hmac
            actual = app.pbkdf2_sha256(password, salt, 100)
        finally:
            hashlib.pbkdf2_hmac = original
        self.assertEqual(actual, expected)

    def test_empty_segments_do_not_recommend_restock(self):
        with app.connect_db() as conn:
            segments = app.segment_statistics(conn)
        self.assertTrue(segments)
        self.assertTrue(all(item["sale_count"] == 0 for item in segments))
        self.assertTrue(all(item["suggested_restock"] == 0 for item in segments))

    def test_vehicle_inventory_event_and_audit(self):
        car = self.make_car()
        with app.connect_db() as conn:
            updated = app.update_inventory(
                conn,
                car["id"],
                {"status": "已预订", "current_price": 97000, "remark": "客户支付定金"},
                "tester",
            )
            summary = app.inventory_summary(conn)
            self.assertEqual(updated["status"], "已预订")
            self.assertEqual(updated["current_price"], 97000.0)
            self.assertEqual(summary["inventory_count"], 1)
            event_types = [item["event_type"] for item in app.car_events(conn, car["id"])]
            self.assertIn("状态变更", event_types)
            self.assertIn("调价", event_types)
            self.assertGreaterEqual(len(app.list_audit_logs(conn)), 2)

    def test_sale_cost_profit_and_monthly_turnover(self):
        car = self.make_car()
        with app.connect_db() as conn:
            app.create_cost(
                conn,
                car["id"],
                {"cost_type": "整备成本", "cost_amount": 5000, "cost_date": "2026-01-05"},
                "tester",
            )
            sale = app.create_sale(
                conn,
                {
                    "car_id": car["id"],
                    "sale_date": "2026-02-01",
                    "sale_price": 103000,
                    "finance_income": 3000,
                    "transfer_fee": 1000,
                },
                "tester",
            )
            self.assertEqual(sale["net_profit"], 15000.0)
            february = app.monthly_statistics(conn, 2026)[1]
            self.assertEqual(february["sale_count"], 1)
            self.assertGreater(february["inventory_turnover_rate"], 0)
            dashboard = app.dashboard(conn)
            self.assertEqual(len(dashboard["year_monthly"]), 12)
            self.assertEqual(dashboard["year_monthly"][1]["total_profit"], 15000.0)

    def test_invalid_dates_amounts_and_manual_sold_state(self):
        with self.assertRaises(ValueError):
            self.make_car(status="已售出")
        car = self.make_car()
        with app.connect_db() as conn:
            with self.assertRaises(ValueError):
                app.create_cost(
                    conn,
                    car["id"],
                    {"cost_type": "整备成本", "cost_amount": 0, "cost_date": "2026-01-05"},
                    "tester",
                )
            with self.assertRaises(ValueError):
                app.create_sale(
                    conn,
                    {"car_id": car["id"], "sale_date": "2025-12-31", "sale_price": 100000},
                    "tester",
                )

    def test_prediction_and_backup_exclude_passwords(self):
        self.make_car()
        with app.connect_db() as conn:
            predictions = app.car_predictions(conn)
            self.assertEqual(len(predictions), 1)
            self.assertEqual(predictions[0]["confidence"], "低")
            self.assertGreaterEqual(predictions[0]["score"], 0)
            backup = app.backup_payload(conn)
            self.assertEqual(backup["format"], "car-manager-backup")
            self.assertEqual(backup["version"], 4)
            self.assertIn("market_listing", backup["database"])
            self.assertNotIn("users", backup["database"])

    def test_upload_signature_and_url_validation(self):
        self.assertTrue(app.upload_signature_matches(".png", b"\x89PNG\r\n\x1a\npayload"))
        self.assertFalse(app.upload_signature_matches(".png", b"<html>"))
        self.assertEqual(
            app.validate_file_url("/api/uploads/0123456789abcdef0123456789abcdef.png"),
            "/api/uploads/0123456789abcdef0123456789abcdef.png",
        )
        with self.assertRaises(ValueError):
            app.validate_file_url("javascript:alert(1)")


if __name__ == "__main__":
    unittest.main()
