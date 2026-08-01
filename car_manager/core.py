from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Iterable


CAR_STATUSES = ("整备中", "在售", "已预订", "已售出", "下架", "已退车")
ACTIVE_STOCK_STATUSES = {"整备中", "在售", "已预订"}
UNSOLD_STATUSES = {"整备中", "在售", "已预订", "下架"}
RISK_STOCK_STATUSES = {"整备中", "在售", "已预订"}

COST_TYPES = ("整备成本", "平台费用", "运输费用", "过户费用", "金融成本", "售后成本", "其他成本")


@dataclass(frozen=True)
class PriceSegment:
    label: str
    min_cents: int | None
    max_cents: int | None

    def contains(self, cents: int) -> bool:
        if self.min_cents is not None and cents < self.min_cents:
            return False
        if self.max_cents is not None and cents >= self.max_cents:
            return False
        return True


PRICE_SEGMENTS = (
    PriceSegment("5万以下", None, 5_000_000),
    PriceSegment("5-8万", 5_000_000, 8_000_000),
    PriceSegment("8-12万", 8_000_000, 12_000_000),
    PriceSegment("12-20万", 12_000_000, 20_000_000),
    PriceSegment("20万以上", 20_000_000, None),
)


def today_iso() -> str:
    return date.today().isoformat()


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def clean_text(value: object, default: str = "") -> str:
    if value is None:
        return default
    return str(value).strip()


def yuan_to_cents(value: object) -> int:
    if value is None or value == "":
        return 0
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise ValueError(f"金额格式不正确：{value!r}") from None
    cents = (amount * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(cents)


def cents_to_yuan(value: int | None) -> float:
    return float((Decimal(value or 0) / Decimal("100")).quantize(Decimal("0.01")))


def parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        raise ValueError(f"日期格式应为 YYYY-MM-DD：{value!r}") from None


def inventory_days(purchase_date: str | None, sale_date: str | None = None, as_of: date | None = None) -> int:
    start = parse_date(purchase_date)
    if start is None:
        return 0
    end = parse_date(sale_date) if sale_date else (as_of or date.today())
    if end is None:
        return 0
    return max((end - start).days, 0)


def net_profit_cents(
    sale_price_cents: int,
    finance_income_cents: int,
    purchase_price_cents: int,
    total_cost_cents: int,
    transfer_fee_cents: int = 0,
) -> int:
    return sale_price_cents + finance_income_cents - purchase_price_cents - total_cost_cents - transfer_fee_cents


def profit_rate(net_profit: int, purchase_price: int) -> float:
    if purchase_price <= 0:
        return 0.0
    return round(net_profit / purchase_price, 4)


def price_segment_from_cents(cents: int | None) -> str:
    amount = cents or 0
    for segment in PRICE_SEGMENTS:
        if segment.contains(amount):
            return segment.label
    return PRICE_SEGMENTS[-1].label


def validate_status(status: str) -> str:
    value = clean_text(status, "整备中")
    if value not in CAR_STATUSES:
        raise ValueError(f"车辆状态不在允许范围内：{value}")
    return value


def validate_cost_type(cost_type: str) -> str:
    value = clean_text(cost_type, "其他成本")
    if value not in COST_TYPES:
        raise ValueError(f"成本类型不在允许范围内：{value}")
    return value


def restock_quantity(forecast_sales: float, safety_stock: int, current_stock: int) -> int:
    return max(int(round(forecast_sales + safety_stock - current_stock)), 0)


def moving_average(values: Iterable[int | float], window: int = 3) -> float:
    items = [float(v) for v in values]
    if not items:
        return 0.0
    recent = items[-window:]
    return round(sum(recent) / len(recent), 2)


def inventory_risk_level(days: int, warning_days: int = 60, critical_days: int = 90) -> str:
    if warning_days <= 0 or critical_days <= warning_days:
        raise ValueError("库存预警阈值必须满足：0 < 预警天数 < 严重天数")
    if days >= critical_days:
        return "critical"
    if days >= warning_days:
        return "warning"
    return "normal"


def smoothed_probability(successes: int, total: int, prior: float = 0.5, strength: float = 5.0) -> float:
    if total < 0 or successes < 0 or successes > total:
        raise ValueError("成功数必须位于 0 到样本总数之间")
    if not 0 <= prior <= 1 or strength < 0:
        raise ValueError("先验概率必须位于 0 到 1 之间，先验强度不能为负")
    denominator = total + strength
    if denominator == 0:
        return round(prior, 4)
    return round((successes + prior * strength) / denominator, 4)


def inventory_turnover_rate(sale_count: int, average_inventory: float) -> float:
    if average_inventory <= 0:
        return 0.0
    return round(sale_count / average_inventory, 4)


def clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(value, maximum))


def saleability_score(
    probability_30_days: float,
    expected_profit_rate: float,
    expected_inventory_days: float,
) -> int:
    probability_component = clamp(probability_30_days, 0, 1) * 60
    profit_component = clamp(expected_profit_rate, -0.1, 0.3)
    profit_component = ((profit_component + 0.1) / 0.4) * 20
    speed_component = 1 - (clamp(expected_inventory_days, 15, 120) - 15) / 105
    speed_component = clamp(speed_component, 0, 1) * 20
    return int(round(clamp(probability_component + profit_component + speed_component, 0, 100)))
