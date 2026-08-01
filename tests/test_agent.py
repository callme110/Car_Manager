import os
import unittest
from pathlib import Path

from car_manager import app
from car_manager.agent import (
    LocalVehicleExtractor,
    agent_status,
    create_conversation,
    get_conversation,
    process_agent_message,
    record_valuation_feedback,
    save_valuation_draft,
    search_internal_comparables,
)
from car_manager.market import upsert_market_records
from car_manager.valuation import InsufficientValuationData, estimate_vehicle_value


class AgentValuationFlowTest(unittest.TestCase):
    def setUp(self):
        self.original_db_path = app.DB_PATH
        self.test_db_path = Path(__file__).resolve().parent / ".runtime_agent_test.sqlite3"
        self.cleanup_test_database()
        app.DB_PATH = self.test_db_path
        app.init_db()

    def tearDown(self):
        app.DB_PATH = self.original_db_path
        self.cleanup_test_database()

    def cleanup_test_database(self):
        for suffix in ("", "-journal", "-wal", "-shm"):
            Path(str(self.test_db_path) + suffix).unlink(missing_ok=True)

    def create_sold_camry(self, index, year, mileage, purchase_price, sale_price, condition="B"):
        with app.connect_db() as conn:
            car = app.create_car(
                conn,
                {
                    "brand": "丰田",
                    "model": "凯美瑞",
                    "year_version": f"{year}款",
                    "license_year": year,
                    "first_registration_month": f"{year}-06",
                    "mileage": mileage,
                    "city": "成都",
                    "condition_level": condition,
                    "purchase_date": f"2025-0{index}-01",
                    "purchase_price": purchase_price,
                    "expected_price": sale_price + 2000,
                    "current_price": sale_price + 1000,
                    "status": "在售",
                },
                "tester",
            )
            app.create_sale(
                conn,
                {
                    "car_id": car["id"],
                    "sale_date": f"2025-0{index}-25",
                    "sale_price": sale_price,
                    "finance_income": 0,
                    "transfer_fee": 800,
                },
                "tester",
            )

    def seed_history(self):
        self.create_sold_camry(1, 2019, 98000, 76000, 93000)
        self.create_sold_camry(2, 2020, 82000, 82000, 101000)
        self.create_sold_camry(3, 2020, 72000, 85000, 104000, "A")
        self.create_sold_camry(4, 2021, 64000, 90000, 110000)
        self.create_sold_camry(5, 2022, 48000, 98000, 119000)

    def test_local_extractor_understands_chinese_vehicle_description(self):
        profile = LocalVehicleExtractor().extract(
            "2020 年凯美瑞 2.0G 豪华版，8 万公里，无重大事故，两处做漆，在成都，一手车",
            {},
            [],
        )
        self.assertEqual(profile["brand"], "丰田")
        self.assertEqual(profile["model"], "凯美瑞")
        self.assertEqual(profile["license_year"], 2020)
        self.assertEqual(profile["mileage_km"], 80000)
        self.assertEqual(profile["city"], "成都")
        self.assertEqual(profile["paint_panels"], 2)
        self.assertEqual(profile["transfer_count"], 0)
        self.assertEqual(profile["accident_level"], "none")
        self.assertFalse(profile["structural_damage"])

    def test_agent_asks_for_missing_fields_then_returns_explainable_valuation(self):
        self.seed_history()
        with app.connect_db() as conn:
            conversation = create_conversation(conn, "admin")
            first = process_agent_message(conn, conversation["id"], "admin", "有一台凯美瑞准备收")
            self.assertEqual(first["payload"]["state"], "NEED_MORE_INFO")
            missing = {item["key"] for item in first["payload"]["missing_fields"]}
            self.assertIn("license_year", missing)
            self.assertIn("mileage_km", missing)

            second = process_agent_message(
                conn,
                conversation["id"],
                "admin",
                "2020 年，8 万公里，无重大事故，两处做漆，在成都",
            )
            self.assertEqual(second["payload"]["state"], "RESULT_READY")
            valuation = second["payload"]["valuation"]
            pricing = valuation["pricing"]
            self.assertGreater(pricing["suggested_open_price"], 0)
            self.assertLessEqual(pricing["suggested_open_price"], pricing["target_purchase_price"])
            self.assertLessEqual(pricing["target_purchase_price"], pricing["absolute_ceiling_price"])
            self.assertLess(pricing["target_purchase_price"], pricing["retail_p50"])
            self.assertGreaterEqual(valuation["evidence"]["sample_count"], 2)
            self.assertTrue(valuation["comparables"])

            stored = get_conversation(conn, conversation["id"], "admin")
            self.assertEqual(stored["agent_state"], "RESULT_READY")
            self.assertEqual(stored["vehicle_profile"]["model"], "凯美瑞")
            self.assertGreater(conn.execute("SELECT COUNT(*) FROM valuation_result").fetchone()[0], 0)
            self.assertGreater(conn.execute("SELECT COUNT(*) FROM valuation_comparable").fetchone()[0], 0)

    def test_mileage_sensitivity_and_draft_idempotency(self):
        self.seed_history()
        with app.connect_db() as conn:
            samples = search_internal_comparables(conn)
            common = {
                "brand": "丰田",
                "model": "凯美瑞",
                "license_year": 2020,
                "city": "成都",
                "condition_level": "B",
                "condition_summary": "无重大事故；两处做漆",
            }
            low_mileage = estimate_vehicle_value({**common, "mileage_km": 50000}, samples)
            high_mileage = estimate_vehicle_value({**common, "mileage_km": 120000}, samples)
            self.assertGreater(
                low_mileage["pricing"]["target_purchase_price"],
                high_mileage["pricing"]["target_purchase_price"],
            )

            conversation = create_conversation(conn, "admin")
            result = process_agent_message(
                conn,
                conversation["id"],
                "admin",
                "2020 年凯美瑞，8 万公里，无重大事故，两处做漆，在成都",
            )
            result_id = result["payload"]["result_id"]
            first_draft = save_valuation_draft(conn, result_id, "admin")
            second_draft = save_valuation_draft(conn, result_id, "admin")
            self.assertEqual(first_draft["id"], second_draft["id"])
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM purchase_draft").fetchone()[0], 1)

    def test_empty_history_refuses_to_guess_price(self):
        with app.connect_db() as conn:
            conversation = create_conversation(conn, "admin")
            result = process_agent_message(
                conn,
                conversation["id"],
                "admin",
                "2020 年凯美瑞，8 万公里，无重大事故，在成都",
            )
            self.assertEqual(result["payload"]["state"], "REVIEW_REQUIRED")
            self.assertIn("不会在没有证据时猜测价格", result["content"])

    def test_named_external_transaction_can_support_a_low_confidence_valuation(self):
        with app.connect_db() as conn:
            upsert_market_records(
                conn,
                [
                    {
                        "source_name": "公开平台测试源",
                        "external_id": "urv-2017-001",
                        "source_type": "external_transaction",
                        "brand": "本田",
                        "model": "UR-V",
                        "license_year": 2017,
                        "mileage_km": 89000,
                        "city": "南京",
                        "price_yuan": 74700,
                        "observed_at": "2026-07-31T10:00:00",
                        "days_to_sell": 7,
                        "source_url": "https://example.com/source",
                        "is_anonymized": 0,
                        "raw_json": {"snapshot": True},
                    }
                ],
            )
            samples = search_internal_comparables(conn)
            result = estimate_vehicle_value(
                {
                    "brand": "本田",
                    "model": "UR-V",
                    "license_year": 2017,
                    "mileage_km": 89000,
                    "city": "南京",
                    "condition_summary": "车况未知",
                },
                samples,
                as_of=__import__("datetime").date(2026, 7, 31),
            )

        external = [item for item in samples if item["source_type"] == "external_transaction"]
        self.assertEqual(len(external), 1)
        self.assertTrue(result["evidence"]["external_market_connected"])
        self.assertEqual(result["confidence"]["level"], "low")
        self.assertTrue(any("外部公开样本" in item for item in result["warnings"]))

    def test_negative_confirmation_never_saves_draft(self):
        self.seed_history()
        with app.connect_db() as conn:
            conversation = create_conversation(conn, "admin")
            process_agent_message(
                conn,
                conversation["id"],
                "admin",
                "2020 年凯美瑞，8 万公里，无重大事故，两处做漆，在成都",
            )
            pending = process_agent_message(conn, conversation["id"], "admin", "保存采购草稿")
            self.assertEqual(pending["payload"]["action"], "confirm_save_draft")
            cancelled = process_agent_message(
                conn,
                conversation["id"],
                "admin",
                "不确认，不同意保存",
            )
            self.assertEqual(cancelled["payload"]["action"], "save_draft_cancelled")
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM purchase_draft").fetchone()[0], 0)

    def test_unrelated_brand_history_is_not_used_for_price(self):
        with app.connect_db() as conn:
            car = app.create_car(
                conn,
                {
                    "brand": "保时捷",
                    "model": "卡宴",
                    "year_version": "2020款",
                    "license_year": 2020,
                    "mileage": 60000,
                    "city": "成都",
                    "condition_level": "B",
                    "purchase_date": "2025-01-01",
                    "purchase_price": 600000,
                    "expected_price": 720000,
                    "current_price": 700000,
                    "status": "在售",
                },
                "tester",
            )
            app.create_sale(
                conn,
                {
                    "car_id": car["id"],
                    "sale_date": "2025-02-01",
                    "sale_price": 686000,
                    "finance_income": 0,
                    "transfer_fee": 800,
                },
                "tester",
            )
            with self.assertRaises(InsufficientValuationData):
                estimate_vehicle_value(
                    {
                        "brand": "丰田",
                        "model": "凯美瑞",
                        "license_year": 2020,
                        "mileage_km": 80000,
                        "condition_summary": "无重大事故",
                    },
                    search_internal_comparables(conn),
                )

    def test_unknown_values_end_question_loop_and_lower_confidence(self):
        self.seed_history()
        with app.connect_db() as conn:
            conversation = create_conversation(conn, "admin")
            first = process_agent_message(conn, conversation["id"], "admin", "有一台凯美瑞")
            self.assertEqual(first["payload"]["state"], "NEED_MORE_INFO")
            result = process_agent_message(
                conn,
                conversation["id"],
                "admin",
                "年份未知，里程未知，车况未知",
            )
            self.assertEqual(result["payload"]["state"], "RESULT_READY")
            self.assertEqual(result["payload"]["vehicle_profile"]["license_year"], "unknown")
            self.assertEqual(result["payload"]["vehicle_profile"]["mileage_km"], "unknown")
            self.assertLess(result["payload"]["valuation"]["confidence"]["score"], 0.75)

    def test_profit_floor_and_admin_budget_are_enforced(self):
        self.seed_history()
        with app.connect_db() as conn:
            profile = {
                "brand": "丰田",
                "model": "凯美瑞",
                "license_year": 2020,
                "mileage_km": 80000,
                "city": "成都",
                "condition_level": "B",
                "condition_summary": "无重大事故",
                "target_profit_rate": 0.04,
            }
            result = estimate_vehicle_value(
                profile,
                search_internal_comparables(conn),
                target_profit_rate=0.10,
                minimum_profit_rate=0.07,
                max_purchase_budget_cents=7_400_000,
            )
            self.assertLessEqual(result["_cents"]["absolute_ceiling_price"], 7_400_000)
            self.assertLessEqual(
                result["_cents"]["target_purchase_price"],
                result["_cents"]["absolute_ceiling_price"],
            )
            self.assertGreaterEqual(result["economics"]["expected_profit_rate"], 0.10)
            self.assertTrue(any("管理员目标利润率" in item for item in result["warnings"]))

    def test_invalid_profile_and_negative_feedback_are_rejected(self):
        self.seed_history()
        with app.connect_db() as conn:
            conversation = create_conversation(conn, "admin")
            with self.assertRaisesRegex(ValueError, "上牌年份"):
                process_agent_message(
                    conn,
                    conversation["id"],
                    "admin",
                    "2099 年凯美瑞，-1 公里，无重大事故，在成都",
                )
            another = create_conversation(conn, "admin")
            with self.assertRaisesRegex(ValueError, "里程"):
                process_agent_message(
                    conn,
                    another["id"],
                    "admin",
                    "2020 年凯美瑞，-1 公里，无重大事故，在成都",
                )

            valid = process_agent_message(
                conn,
                conversation["id"],
                "admin",
                "2020 年凯美瑞，8 万公里，无重大事故，在成都",
            )
            with self.assertRaisesRegex(ValueError, "不能为负数"):
                record_valuation_feedback(
                    conn,
                    valid["payload"]["result_id"],
                    "admin",
                    {
                        "decision": "purchased",
                        "actual_purchase_price": -1,
                        "actual_inventory_days": 20,
                    },
                )
            with self.assertRaisesRegex(ValueError, "库存天数"):
                record_valuation_feedback(
                    conn,
                    valid["payload"]["result_id"],
                    "admin",
                    {
                        "decision": "purchased",
                        "actual_purchase_price": 80000,
                        "actual_inventory_days": -1,
                    },
                )

    def test_openai_provider_is_opt_in(self):
        old_provider = os.environ.pop("CAR_MANAGER_AGENT_PROVIDER", None)
        try:
            status = agent_status()
            self.assertEqual(status["provider"], "local")
            self.assertEqual(status["pricing_authority"], "deterministic_engine")
        finally:
            if old_provider is not None:
                os.environ["CAR_MANAGER_AGENT_PROVIDER"] = old_provider


if __name__ == "__main__":
    unittest.main()
