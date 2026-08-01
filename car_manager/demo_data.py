from __future__ import annotations

import csv
import json
import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from . import app
from .core import cents_to_yuan, net_profit_cents, yuan_to_cents


ROOT = Path(__file__).resolve().parent.parent
REFERENCE_CSV = ROOT / "data" / "market_samples_guazi.csv"
DEMO_SOURCE = "经营模拟数据（瓜子公开成交校准）"
DEMO_OPERATOR = "simulation-agent"
DEMO_CODE_PREFIX = "SIM-"
DEMO_VERSION = "business-demo-v1.0"


@dataclass(frozen=True)
class MarketTemplate:
    brand: str
    model: str
    trim: str
    license_year: int
    mileage_km: int
    city: str
    reference_price: int
    external_id: str
    source_url: str
    energy_type: str
    displacement: str
    calibration_source: str
    calibration_type: str


MODEL_METADATA = {
    "宝来": ("汽油", "1.6L"),
    "电动MINI COOPER": ("纯电", "电动"),
    "速腾": ("汽油", "1.4T"),
    "CS55PLUS": ("汽油", "1.5T"),
    "VV7": ("汽油", "2.0T"),
    "UR-V": ("汽油", "2.0T"),
}

ADDITIONAL_TEMPLATES = (
    MarketTemplate(
        brand="奥迪",
        model="A6L",
        trim="2018款 30周年年型 35 TFSI 时尚型",
        license_year=2018,
        mileage_km=136_400,
        city="金昌",
        reference_price=107_000,
        external_id="guazi-jinchang-a6l-2018-136400-107000",
        source_url="https://www.guazi.com/jinchang/audi/audi-a6l/",
        energy_type="汽油",
        displacement="2.0T",
        calibration_source="瓜子二手车公开在售页面快照",
        calibration_type="external_listing",
    ),
    MarketTemplate(
        brand="奥迪",
        model="A6L",
        trim="2021款 45 TFSI quattro 尊享动感型",
        license_year=2021,
        mileage_km=109_800,
        city="合肥",
        reference_price=233_700,
        external_id="guazi-car-161009150",
        source_url="https://www.guazi.com/car-detail/c161009150307207.html",
        energy_type="汽油",
        displacement="2.0T",
        calibration_source="瓜子二手车公开成交车源页快照",
        calibration_type="external_transaction",
    ),
)


def load_market_templates(path: Path = REFERENCE_CSV) -> list[MarketTemplate]:
    if not path.exists():
        raise FileNotFoundError(f"缺少公开成交校准文件：{path}")
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    templates = []
    for row in rows:
        model = row["model"].strip()
        energy_type, displacement = MODEL_METADATA.get(model, ("未记录", "未记录"))
        templates.append(
            MarketTemplate(
                brand=row["brand"].strip(),
                model=model,
                trim=row["trim"].strip(),
                license_year=int(row["license_year"]),
                mileage_km=int(row["mileage_km"]),
                city=row["city"].strip(),
                reference_price=int(float(row["price_yuan"])),
                external_id=row["external_id"].strip(),
                source_url=row["source_url"].strip(),
                energy_type=energy_type,
                displacement=displacement,
                calibration_source="瓜子二手车公开近期成交快照",
                calibration_type="external_transaction",
            )
        )
    if not templates:
        raise ValueError("公开成交校准文件中没有有效记录")
    templates.extend(ADDITIONAL_TEMPLATES)
    return templates


def _round_hundred(value: float) -> int:
    return max(100, int(round(value / 100)) * 100)


def _retail_price(template: MarketTemplate, index: int) -> tuple[int, int, str]:
    mileage_delta = ((index * 7_919) % 50_001) - 25_000
    mileage = max(1_000, template.mileage_km + mileage_delta)
    condition = ("A", "B", "B", "C")[index % 4]
    condition_factor = {"A": 1.035, "B": 1.0, "C": 0.925}[condition]
    mileage_factor = max(0.88, min(1.10, 1 - (mileage - template.mileage_km) / 500_000))
    scenario_factor = 1 + (((index * 13) % 9) - 4) * 0.0075
    price = _round_hundred(template.reference_price * condition_factor * mileage_factor * scenario_factor)
    return price, mileage, condition


def _cost_specs(retail_price: int, condition: str, index: int) -> list[tuple[str, int, str]]:
    condition_rate = {"A": 0.018, "B": 0.032, "C": 0.055}[condition]
    costs = [("整备成本", max(350, _round_hundred(retail_price * condition_rate)), "模拟检测与整备")]
    if index % 2 == 0:
        costs.append(("平台费用", max(100, _round_hundred(retail_price * 0.006)), "模拟平台服务费"))
    if index % 3 == 0:
        costs.append(("运输费用", 400 + (index % 5) * 150, "模拟车辆调运"))
    if index % 7 == 0:
        costs.append(("售后成本", 300 + (index % 4) * 200, "模拟售后准备金"))
    return costs


def _dated_costs(
    specs: list[tuple[str, int, str]], purchase_date: date, end_date: date
) -> list[dict]:
    available_days = max((end_date - purchase_date).days, 0)
    result = []
    for offset, (cost_type, amount, remark) in enumerate(specs, start=1):
        cost_day = purchase_date + timedelta(days=min(offset * 3, available_days))
        result.append(
            {
                "cost_type": cost_type,
                "cost_amount": amount,
                "cost_date": cost_day.isoformat(),
                "remark": f"[模拟数据] {remark}",
            }
        )
    return result


def generate_demo_cases(
    count: int = 100,
    *,
    as_of: date | None = None,
    reference_path: Path = REFERENCE_CSV,
) -> list[dict]:
    if not 1 <= count <= 500:
        raise ValueError("模拟车辆数量必须位于 1 到 500 之间")
    as_of = as_of or date.today()
    templates = load_market_templates(reference_path)
    sold_count = round(count * 0.72)
    unsold_count = count - sold_count
    delisted_count = min(2, max(0, unsold_count // 10))
    active_count = unsold_count - delisted_count
    critical_count = round(active_count * 0.21)
    warning_count = round(active_count * 0.25)
    colors = ("白色", "黑色", "银色", "蓝色", "灰色", "红色")
    sale_channels = ("门店零售", "线上平台", "客户转介绍", "同行批售")
    salespeople = ("模拟员工-李", "模拟员工-王", "模拟员工-陈", "模拟员工-赵")
    inventory_days_pattern = (14, 21, 28, 35, 48, 62, 76, 96)
    cases: list[dict] = []

    for index in range(count):
        template = templates[index % len(templates)]
        retail_price, mileage, condition = _retail_price(template, index)
        inspection = {
            "data_origin": "simulation",
            "calibration_source": template.calibration_source,
            "calibration_type": template.calibration_type,
            "calibration_external_id": template.external_id,
            "calibration_url": template.source_url,
            "scenario_index": index + 1,
        }
        base_car = {
            "car_code": f"{DEMO_CODE_PREFIX}{as_of.year}-{index + 1:03d}",
            "brand": template.brand,
            "model": template.model,
            "year_version": template.trim,
            "license_year": template.license_year,
            "first_registration_month": f"{template.license_year}-{(index % 12) + 1:02d}",
            "mileage": mileage,
            "color": colors[index % len(colors)],
            "energy_type": template.energy_type,
            "displacement": template.displacement,
            "configuration": template.trim,
            "condition_level": condition,
            "city": template.city,
            "transfer_count": index % 3,
            "usage_type": "非营运",
            "accident_level": "cosmetic" if condition == "C" else "none",
            "paint_panels": {"A": 0, "B": 1, "C": 3}[condition],
            "replaced_panels": 1 if condition == "C" and index % 2 == 0 else 0,
            "structural_damage": False,
            "maintenance_score": {"A": 0.95, "B": 0.82, "C": 0.68}[condition],
            "inspection_json": json.dumps(inspection, ensure_ascii=False, separators=(",", ":")),
            "source_channel": DEMO_SOURCE,
            "photo_url": "",
            "remark": "[模拟数据] 用于经营看板、利润报表和库存分析演示",
        }

        if index < sold_count:
            sale_month = index % as_of.month + 1
            sale_day = min(5 + ((index // as_of.month) * 4 + index) % 20, 26)
            sale_date = date(as_of.year, sale_month, sale_day)
            holding_days = inventory_days_pattern[index % len(inventory_days_pattern)]
            purchase_date = sale_date - timedelta(days=holding_days)
            cost_specs = _cost_specs(retail_price, condition, index)
            costs = _dated_costs(cost_specs, purchase_date, sale_date)
            total_cost = sum(item[1] for item in cost_specs)
            finance_income = 0 if index % 4 else max(300, _round_hundred(retail_price * 0.008))
            transfer_fee = 300 + (index % 5) * 150
            if sale_month == 3:
                desired_profit = -_round_hundred(retail_price * 0.055)
            elif index % 19 == 0:
                desired_profit = -_round_hundred(retail_price * 0.018)
            else:
                desired_profit = _round_hundred(retail_price * (0.06 + (index % 5) * 0.015))
            purchase_price = retail_price + finance_income - total_cost - transfer_fee - desired_profit
            if purchase_price <= 0:
                raise ValueError(f"模拟案例 {index + 1} 的购入价格无效")
            car = {
                **base_car,
                "purchase_date": purchase_date.isoformat(),
                "purchase_price": purchase_price,
                "expected_price": _round_hundred(retail_price * 1.04),
                "current_price": _round_hundred(retail_price * 1.02),
                "status": "在售",
            }
            sale = {
                "sale_date": sale_date.isoformat(),
                "sale_price": retail_price,
                "customer_name": f"模拟客户-{index + 1:03d}",
                "customer_phone": "",
                "sale_channel": sale_channels[index % len(sale_channels)],
                "salesperson": salespeople[index % len(salespeople)],
                "finance_income": finance_income,
                "transfer_fee": transfer_fee,
                "remark": f"[模拟数据] 目标净利润 {desired_profit} 元",
            }
            cases.append({"car": car, "costs": costs, "sale": sale})
            continue

        slot = index - sold_count
        if slot < active_count:
            if slot < critical_count:
                age_days = 100 + slot * 8
            elif slot < critical_count + warning_count:
                age_days = 66 + (slot - critical_count) * 4
            else:
                age_days = 8 + ((slot * 7) % 45)
            status = "整备中" if slot % 7 == 0 else "已预订" if slot % 8 == 0 else "在售"
        else:
            age_days = 45 + slot
            status = "下架"
        purchase_date = as_of - timedelta(days=age_days)
        cost_specs = _cost_specs(retail_price, condition, index)
        costs = _dated_costs(cost_specs, purchase_date, as_of)
        total_cost = sum(item[1] for item in cost_specs)
        purchase_price = max(500, _round_hundred(retail_price * (0.76 + (index % 4) * 0.02)) - total_cost)
        markdown = 0.91 if age_days >= 90 else 0.95 if age_days >= 60 else 0.99
        current_price = _round_hundred(retail_price * markdown)
        car = {
            **base_car,
            "purchase_date": purchase_date.isoformat(),
            "purchase_price": purchase_price,
            "expected_price": _round_hundred(retail_price * 1.03),
            "current_price": current_price,
            "status": status,
        }
        cases.append({"car": car, "costs": costs, "sale": None})
    return cases


def reset_demo_data(conn: sqlite3.Connection) -> int:
    count = conn.execute(
        "SELECT COUNT(*) FROM car_info WHERE source_channel=? AND car_code LIKE ?",
        (DEMO_SOURCE, f"{DEMO_CODE_PREFIX}%"),
    ).fetchone()[0]
    conn.execute(
        "DELETE FROM car_info WHERE source_channel=? AND car_code LIKE ?",
        (DEMO_SOURCE, f"{DEMO_CODE_PREFIX}%"),
    )
    conn.execute("DELETE FROM audit_log WHERE username=?", (DEMO_OPERATOR,))
    return count


def seed_demo_data(
    conn: sqlite3.Connection,
    *,
    count: int = 100,
    as_of: date | None = None,
    reset: bool = False,
) -> dict:
    existing = conn.execute(
        "SELECT COUNT(*) FROM car_info WHERE source_channel=? AND car_code LIKE ?",
        (DEMO_SOURCE, f"{DEMO_CODE_PREFIX}%"),
    ).fetchone()[0]
    if reset:
        reset_demo_data(conn)
        existing = 0
    if existing:
        if existing != count:
            raise ValueError(f"已有 {existing} 辆模拟车辆；请使用 --reset 重新生成 {count} 辆")
        summary = demo_summary(conn)
        summary["idempotent"] = True
        return summary

    cases = generate_demo_cases(count, as_of=as_of)
    for case in cases:
        car = app.create_car(conn, case["car"], DEMO_OPERATOR)
        for cost in case["costs"]:
            app.create_cost(conn, car["id"], cost, DEMO_OPERATOR)
        if case["sale"]:
            app.create_sale(conn, {"car_id": car["id"], **case["sale"]}, DEMO_OPERATOR)
    errors = validate_demo_data(conn, expected_count=count, as_of=as_of)
    if errors:
        raise RuntimeError("模拟数据完整性校验失败：" + "；".join(errors))
    summary = demo_summary(conn)
    summary["idempotent"] = False
    return summary


def _demo_sale_rows(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT s.*, c.purchase_date, c.purchase_price_cents, c.status,
               COALESCE((SELECT SUM(cost_amount_cents) FROM car_cost WHERE car_id=c.id), 0) AS total_cost_cents
        FROM sale_record s
        JOIN car_info c ON c.id=s.car_id
        WHERE c.source_channel=? AND c.car_code LIKE ?
        ORDER BY s.sale_date, s.id
        """,
        (DEMO_SOURCE, f"{DEMO_CODE_PREFIX}%"),
    ).fetchall()


def validate_demo_data(
    conn: sqlite3.Connection,
    *,
    expected_count: int = 100,
    as_of: date | None = None,
) -> list[str]:
    as_of = as_of or date.today()
    errors = []
    car_count = conn.execute(
        "SELECT COUNT(*) FROM car_info WHERE source_channel=? AND car_code LIKE ?",
        (DEMO_SOURCE, f"{DEMO_CODE_PREFIX}%"),
    ).fetchone()[0]
    if car_count != expected_count:
        errors.append(f"车辆数量为 {car_count}，预期 {expected_count}")
    duplicate_codes = conn.execute(
        """
        SELECT COUNT(*) FROM (
            SELECT car_code FROM car_info WHERE source_channel=? AND car_code LIKE ?
            GROUP BY car_code HAVING COUNT(*) > 1
        )
        """,
        (DEMO_SOURCE, f"{DEMO_CODE_PREFIX}%"),
    ).fetchone()[0]
    if duplicate_codes:
        errors.append("存在重复车辆编号")
    status_mismatches = conn.execute(
        """
        SELECT COUNT(*)
        FROM car_info c
        LEFT JOIN sale_record s ON s.car_id=c.id
        WHERE c.source_channel=? AND c.car_code LIKE ?
          AND ((s.id IS NOT NULL AND c.status!='已售出') OR (s.id IS NULL AND c.status='已售出'))
        """,
        (DEMO_SOURCE, f"{DEMO_CODE_PREFIX}%"),
    ).fetchone()[0]
    if status_mismatches:
        errors.append(f"存在 {status_mismatches} 条销售与状态不一致记录")
    date_errors = conn.execute(
        """
        SELECT COUNT(*)
        FROM car_info c
        LEFT JOIN sale_record s ON s.car_id=c.id
        WHERE c.source_channel=? AND c.car_code LIKE ?
          AND (c.purchase_date > ? OR (s.sale_date IS NOT NULL AND (s.sale_date < c.purchase_date OR s.sale_date > ?)))
        """,
        (DEMO_SOURCE, f"{DEMO_CODE_PREFIX}%", as_of.isoformat(), as_of.isoformat()),
    ).fetchone()[0]
    if date_errors:
        errors.append(f"存在 {date_errors} 条日期顺序错误记录")
    cost_date_errors = conn.execute(
        """
        SELECT COUNT(*)
        FROM car_cost cc
        JOIN car_info c ON c.id=cc.car_id
        LEFT JOIN sale_record s ON s.car_id=c.id
        WHERE c.source_channel=? AND c.car_code LIKE ?
          AND (cc.cost_date < c.purchase_date OR cc.cost_date > COALESCE(s.sale_date, ?))
        """,
        (DEMO_SOURCE, f"{DEMO_CODE_PREFIX}%", as_of.isoformat()),
    ).fetchone()[0]
    if cost_date_errors:
        errors.append(f"存在 {cost_date_errors} 条成本日期越界记录")
    registration_errors = conn.execute(
        """
        SELECT COUNT(*) FROM car_info
        WHERE source_channel=? AND car_code LIKE ?
          AND first_registration_month!=''
          AND first_registration_month || '-01' > purchase_date
        """,
        (DEMO_SOURCE, f"{DEMO_CODE_PREFIX}%"),
    ).fetchone()[0]
    if registration_errors:
        errors.append(f"存在 {registration_errors} 条上牌日期晚于购入日期记录")
    amount_errors = conn.execute(
        """
        SELECT COUNT(*)
        FROM car_info c
        LEFT JOIN sale_record s ON s.car_id=c.id
        WHERE c.source_channel=? AND c.car_code LIKE ?
          AND (c.purchase_price_cents<=0 OR c.expected_price_cents<0 OR c.current_price_cents<0
               OR COALESCE(s.sale_price_cents, 1)<=0 OR COALESCE(s.finance_income_cents, 0)<0
               OR COALESCE(s.transfer_fee_cents, 0)<0)
        """,
        (DEMO_SOURCE, f"{DEMO_CODE_PREFIX}%"),
    ).fetchone()[0]
    if amount_errors:
        errors.append(f"存在 {amount_errors} 条非法金额记录")
    foreign_key_errors = conn.execute("PRAGMA foreign_key_check").fetchall()
    if foreign_key_errors:
        errors.append(f"存在 {len(foreign_key_errors)} 条外键错误")
    event_errors = conn.execute(
        """
        SELECT COUNT(*) FROM car_info c
        WHERE c.source_channel=? AND c.car_code LIKE ?
          AND NOT EXISTS (SELECT 1 FROM car_event e WHERE e.car_id=c.id AND e.event_type='车辆建档')
        """,
        (DEMO_SOURCE, f"{DEMO_CODE_PREFIX}%"),
    ).fetchone()[0]
    sold_event_errors = conn.execute(
        """
        SELECT COUNT(*) FROM car_info c
        WHERE c.source_channel=? AND c.car_code LIKE ? AND c.status='已售出'
          AND NOT EXISTS (SELECT 1 FROM car_event e WHERE e.car_id=c.id AND e.event_type='销售成交')
        """,
        (DEMO_SOURCE, f"{DEMO_CODE_PREFIX}%"),
    ).fetchone()[0]
    if event_errors or sold_event_errors:
        errors.append(f"事件轨迹不完整：建档 {event_errors} 条，成交 {sold_event_errors} 条")
    for row in _demo_sale_rows(conn):
        calculated = net_profit_cents(
            row["sale_price_cents"],
            row["finance_income_cents"],
            row["purchase_price_cents"],
            row["total_cost_cents"],
            row["transfer_fee_cents"],
        )
        serialized = app.serialize_sale(row)
        if yuan_to_cents(serialized["net_profit"]) != calculated:
            errors.append(f"销售记录 {row['id']} 的净利润序列化结果不一致")
    return errors


def demo_summary(conn: sqlite3.Connection) -> dict:
    status_rows = conn.execute(
        """
        SELECT status, COUNT(*) AS count FROM car_info
        WHERE source_channel=? AND car_code LIKE ? GROUP BY status
        """,
        (DEMO_SOURCE, f"{DEMO_CODE_PREFIX}%"),
    ).fetchall()
    sale_rows = _demo_sale_rows(conn)
    profits = [
        net_profit_cents(
            row["sale_price_cents"],
            row["finance_income_cents"],
            row["purchase_price_cents"],
            row["total_cost_cents"],
            row["transfer_fee_cents"],
        )
        for row in sale_rows
    ]
    source_filter = (DEMO_SOURCE, f"{DEMO_CODE_PREFIX}%")
    car_count = conn.execute(
        "SELECT COUNT(*) FROM car_info WHERE source_channel=? AND car_code LIKE ?", source_filter
    ).fetchone()[0]
    cost_count = conn.execute(
        """
        SELECT COUNT(*) FROM car_cost cc JOIN car_info c ON c.id=cc.car_id
        WHERE c.source_channel=? AND c.car_code LIKE ?
        """,
        source_filter,
    ).fetchone()[0]
    return {
        "case_count": car_count,
        "sale_count": len(sale_rows),
        "cost_count": cost_count,
        "status_counts": {row["status"]: row["count"] for row in status_rows},
        "loss_sale_count": sum(value < 0 for value in profits),
        "total_net_profit": cents_to_yuan(sum(profits)),
        "sale_month_count": len({row["sale_date"][:7] for row in sale_rows}),
    }


def export_demo_manifest(
    conn: sqlite3.Connection,
    path: Path,
    *,
    as_of: date | None = None,
) -> dict:
    as_of = as_of or date.today()
    rows = conn.execute(
        """
        SELECT c.car_code, c.brand, c.model, c.status, c.purchase_date,
               c.purchase_price_cents, s.sale_date, s.sale_price_cents,
               s.finance_income_cents, s.transfer_fee_cents,
               COALESCE((SELECT SUM(cost_amount_cents) FROM car_cost WHERE car_id=c.id), 0) AS total_cost_cents
        FROM car_info c
        LEFT JOIN sale_record s ON s.car_id=c.id
        WHERE c.source_channel=? AND c.car_code LIKE ?
        ORDER BY c.car_code
        """,
        (DEMO_SOURCE, f"{DEMO_CODE_PREFIX}%"),
    ).fetchall()
    cases = []
    for row in rows:
        profit = None
        if row["sale_date"]:
            profit = cents_to_yuan(
                net_profit_cents(
                    row["sale_price_cents"],
                    row["finance_income_cents"],
                    row["purchase_price_cents"],
                    row["total_cost_cents"],
                    row["transfer_fee_cents"],
                )
            )
        cases.append(
            {
                "car_code": row["car_code"],
                "vehicle": f"{row['brand']} {row['model']}",
                "status": row["status"],
                "purchase_date": row["purchase_date"],
                "purchase_price": cents_to_yuan(row["purchase_price_cents"]),
                "sale_date": row["sale_date"],
                "sale_price": cents_to_yuan(row["sale_price_cents"]) if row["sale_date"] else None,
                "total_cost": cents_to_yuan(row["total_cost_cents"]),
                "net_profit": profit,
            }
        )
    manifest = {
        "format": "car-manager-business-demo",
        "version": DEMO_VERSION,
        "as_of": as_of.isoformat(),
        "data_classification": "synthetic_business_scenarios",
        "calibration_sources": [
            "data/market_samples_guazi.csv",
            "https://www.guazi.com/jinchang/audi/audi-a6l/",
            "https://www.guazi.com/car-detail/c161009150307207.html",
        ],
        "summary": demo_summary(conn),
        "cases": cases,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest
