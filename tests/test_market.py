import unittest
from pathlib import Path

from car_manager import app
from car_manager.market import list_market_records, normalize_market_record, upsert_market_records


class MarketSampleTest(unittest.TestCase):
    def setUp(self):
        self.original_db_path = app.DB_PATH
        self.test_db_path = Path(__file__).resolve().parent / ".runtime_market_test.sqlite3"
        self.cleanup_test_database()
        app.DB_PATH = self.test_db_path
        app.init_db()

    def tearDown(self):
        app.DB_PATH = self.original_db_path
        self.cleanup_test_database()

    def cleanup_test_database(self):
        for suffix in ("", "-journal", "-wal", "-shm"):
            Path(str(self.test_db_path) + suffix).unlink(missing_ok=True)

    @staticmethod
    def sample(**overrides):
        record = {
            "source_name": "公开平台测试源",
            "external_id": "sold-001",
            "source_type": "external_transaction",
            "brand": "本田",
            "model": "UR-V",
            "trim": "2.0T",
            "registration_date": "2017-06-01",
            "license_year": 2017,
            "mileage_km": 89000,
            "city": "南京",
            "price_yuan": 74700,
            "published_date": "2026-07-30",
            "observed_at": "2026-07-31T10:00:00",
            "days_to_sell": 7,
            "source_url": "https://example.com/source",
            "source_license": "测试许可",
            "is_anonymized": 0,
            "raw_json": {"snapshot": True},
        }
        record.update(overrides)
        return record

    def test_upsert_is_idempotent_and_summary_uses_external_table_only(self):
        with app.connect_db() as conn:
            first = upsert_market_records(conn, [self.sample()])
            second = upsert_market_records(conn, [self.sample(price_yuan=75000)])
            data = list_market_records(conn)
            internal_count = conn.execute("SELECT COUNT(*) FROM car_info").fetchone()[0]

        self.assertEqual(first, {"total": 1, "inserted": 1, "updated": 0})
        self.assertEqual(second, {"total": 1, "inserted": 0, "updated": 1})
        self.assertEqual(data["summary"]["count"], 1)
        self.assertEqual(data["summary"]["named_count"], 1)
        self.assertEqual(data["summary"]["average_price"], 75000.0)
        self.assertEqual(data["items"][0]["price"], 75000.0)
        self.assertEqual(internal_count, 0)

    def test_filters_and_validation(self):
        with app.connect_db() as conn:
            upsert_market_records(
                conn,
                [
                    self.sample(),
                    self.sample(
                        external_id="sold-002",
                        brand="丰田",
                        model="凯美瑞",
                        price_yuan=108000,
                    ),
                ],
            )
            filtered = list_market_records(conn, brand="本田", model="UR-V")

        self.assertEqual(len(filtered["items"]), 1)
        self.assertEqual(filtered["items"][0]["model"], "UR-V")
        with self.assertRaisesRegex(ValueError, "价格"):
            normalize_market_record(self.sample(price_yuan=0))
        with self.assertRaisesRegex(ValueError, "来源地址"):
            normalize_market_record(self.sample(source_url="javascript:alert(1)"))


if __name__ == "__main__":
    unittest.main()
