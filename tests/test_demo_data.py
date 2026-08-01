import re
import unittest
from datetime import date
from pathlib import Path

from car_manager import app
from car_manager.agent import get_inventory_pressure, search_internal_comparables
from car_manager.core import net_profit_cents, price_segment_from_cents, yuan_to_cents
from car_manager.demo_data import (
    generate_demo_cases,
    reset_demo_data,
    seed_demo_data,
    validate_demo_data,
)


class DemoBusinessDataTest(unittest.TestCase):
    def setUp(self):
        self.original_db_path = app.DB_PATH
        self.test_db_path = Path(__file__).resolve().parent / ".runtime_demo_test.sqlite3"
        self.cleanup_test_database()
        app.DB_PATH = self.test_db_path
        app.init_db()

    def tearDown(self):
        app.DB_PATH = self.original_db_path
        self.cleanup_test_database()

    def cleanup_test_database(self):
        for suffix in ("", "-journal", "-wal", "-shm"):
            Path(str(self.test_db_path) + suffix).unlink(missing_ok=True)

    def test_generator_builds_100_complete_deterministic_cases(self):
        first = generate_demo_cases(100, as_of=date(2026, 7, 31))
        second = generate_demo_cases(100, as_of=date(2026, 7, 31))

        self.assertEqual(first, second)
        self.assertEqual(len(first), 100)
        self.assertEqual(sum(case["sale"] is not None for case in first), 72)
        self.assertTrue(all(case["costs"] for case in first))
        self.assertEqual(len({case["car"]["car_code"] for case in first}), 100)
        self.assertTrue(all(case["car"]["source_channel"].startswith("经营模拟数据") for case in first))
        segments = {
            price_segment_from_cents(yuan_to_cents(case["sale"]["sale_price"]))
            for case in first
            if case["sale"]
        }
        self.assertEqual(segments, {"5万以下", "5-8万", "8-12万", "12-20万", "20万以上"})

    def test_seed_is_idempotent_profit_exact_and_reset_preserves_real_data(self):
        as_of = date(2026, 7, 31)
        with app.connect_db() as conn:
            real_car = app.create_car(
                conn,
                {
                    "car_code": "REAL-001",
                    "brand": "真实品牌",
                    "model": "真实车型",
                    "purchase_date": "2026-07-01",
                    "purchase_price": 50000,
                    "expected_price": 60000,
                    "current_price": 59000,
                    "status": "在售",
                    "source_channel": "人工录入",
                },
                "tester",
            )
            first = seed_demo_data(conn, count=20, as_of=as_of)
            second = seed_demo_data(conn, count=20, as_of=as_of)
            errors = validate_demo_data(conn, expected_count=20, as_of=as_of)
            rows = conn.execute(
                """
                SELECT s.*, c.purchase_price_cents,
                       COALESCE((SELECT SUM(cost_amount_cents) FROM car_cost WHERE car_id=c.id), 0) AS total_cost_cents
                FROM sale_record s JOIN car_info c ON c.id=s.car_id
                WHERE c.source_channel LIKE '经营模拟数据%'
                """
            ).fetchall()
            agent_samples = search_internal_comparables(conn)
            simulation_ids = {
                row["id"]
                for row in conn.execute(
                    "SELECT id FROM car_info WHERE source_channel LIKE '经营模拟数据%'"
                ).fetchall()
            }
            inventory_pressure = get_inventory_pressure(conn, {"brand": "大众", "model": "宝来"})
            dashboard = app.dashboard(conn)

            self.assertEqual(first["case_count"], 20)
            self.assertFalse(first["idempotent"])
            self.assertTrue(second["idempotent"])
            self.assertEqual(errors, [])
            self.assertFalse(any(item.get("car_id") in simulation_ids for item in agent_samples))
            self.assertEqual(inventory_pressure, 0)
            self.assertEqual(
                dashboard["inventory_book_margin"],
                dashboard["inventory_listing_value"]
                - dashboard["inventory_purchase_cost"]
                - dashboard["inventory_extra_cost"],
            )
            for row in rows:
                target = int(re.search(r"目标净利润 (-?\d+) 元", row["remark"]).group(1))
                actual = net_profit_cents(
                    row["sale_price_cents"],
                    row["finance_income_cents"],
                    row["purchase_price_cents"],
                    row["total_cost_cents"],
                    row["transfer_fee_cents"],
                )
                self.assertEqual(actual, target * 100)

            removed = reset_demo_data(conn)
            preserved = conn.execute("SELECT id FROM car_info WHERE car_code='REAL-001'").fetchone()
            remaining_demo = conn.execute(
                "SELECT COUNT(*) FROM car_info WHERE source_channel LIKE '经营模拟数据%'"
            ).fetchone()[0]

        self.assertEqual(removed, 20)
        self.assertEqual(preserved["id"], real_car["id"])
        self.assertEqual(remaining_demo, 0)


if __name__ == "__main__":
    unittest.main()
