import unittest

from car_manager.core import (
    cents_to_yuan,
    inventory_risk_level,
    inventory_days,
    inventory_turnover_rate,
    moving_average,
    net_profit_cents,
    price_segment_from_cents,
    profit_rate,
    restock_quantity,
    saleability_score,
    smoothed_probability,
    yuan_to_cents,
)


class CoreBusinessRulesTest(unittest.TestCase):
    def test_money_round_trip(self):
        self.assertEqual(yuan_to_cents("123.456"), 12346)
        self.assertEqual(cents_to_yuan(12346), 123.46)

    def test_profit_formula(self):
        profit = net_profit_cents(
            sale_price_cents=100_000_00,
            finance_income_cents=3_000_00,
            purchase_price_cents=85_000_00,
            total_cost_cents=5_000_00,
            transfer_fee_cents=1_000_00,
        )
        self.assertEqual(profit, 12_000_00)
        self.assertEqual(profit_rate(profit, 85_000_00), 0.1412)

    def test_inventory_days(self):
        self.assertEqual(inventory_days("2026-01-01", "2026-01-31"), 30)
        self.assertEqual(inventory_days("2026-01-31", "2026-01-01"), 0)

    def test_price_segment(self):
        self.assertEqual(price_segment_from_cents(49_999_99), "5万以下")
        self.assertEqual(price_segment_from_cents(50_000_00), "5-8万")
        self.assertEqual(price_segment_from_cents(200_000_00), "20万以上")

    def test_restock_suggestion(self):
        self.assertEqual(moving_average([6, 8, 10], 3), 8)
        self.assertEqual(restock_quantity(8, safety_stock=3, current_stock=2), 9)
        self.assertEqual(restock_quantity(2, safety_stock=1, current_stock=8), 0)

    def test_inventory_risk_and_turnover(self):
        self.assertEqual(inventory_risk_level(59, 60, 90), "normal")
        self.assertEqual(inventory_risk_level(60, 60, 90), "warning")
        self.assertEqual(inventory_risk_level(90, 60, 90), "critical")
        self.assertEqual(inventory_turnover_rate(6, 12), 0.5)

    def test_smoothed_probability_limits_small_samples(self):
        self.assertEqual(smoothed_probability(1, 1, prior=0.5, strength=5), 0.5833)
        self.assertEqual(smoothed_probability(0, 0, prior=0.4, strength=5), 0.4)

    def test_saleability_score_bounds(self):
        self.assertGreater(saleability_score(0.8, 0.15, 25), saleability_score(0.3, 0.02, 90))
        self.assertGreaterEqual(saleability_score(0.0, -1, 999), 0)
        self.assertLessEqual(saleability_score(1.0, 1, 1), 100)


if __name__ == "__main__":
    unittest.main()
