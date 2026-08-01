from __future__ import annotations

import math
from datetime import date
from typing import Iterable

from .core import cents_to_yuan, clamp, inventory_days


ENGINE_VERSION = "valuation-v1.1"
DEFAULT_TARGET_MARGIN = 0.10
DEFAULT_MINIMUM_MARGIN = 0.07


class InsufficientValuationData(ValueError):
    pass


def _text(value: object) -> str:
    return str(value or "").strip()


def _number(value: object, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _integer(value: object) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _round_money(cents: float, step_cents: int = 50_000) -> int:
    if cents <= 0:
        return 0
    return int(round(cents / step_cents) * step_cents)


def _condition_score(value: object, summary: object = "") -> float:
    condition = _text(value).upper()
    description = _text(summary)
    risk_description = description
    for phrase in ("无重大事故", "没有重大事故", "无大事故", "没有事故", "无事故"):
        risk_description = risk_description.replace(phrase, "")
    if any(word in risk_description for word in ("结构件", "重大事故", "大事故", "泡水", "火烧")):
        return 0.15
    if any(word in risk_description for word in ("轻微事故", "覆盖件更换")):
        return 0.5
    if condition in {"A", "优秀", "精品"}:
        return 1.0
    if condition in {"B", "良好"}:
        return 0.76
    if condition in {"C", "一般"}:
        return 0.46
    if condition in {"D", "较差"}:
        return 0.2
    if any(word in description for word in ("做漆", "补漆", "划痕")):
        return 0.7
    if any(word in description for word in ("原版原漆", "无事故", "无重大事故", "精品")):
        return 0.92
    return 0.65


def _configuration_similarity(left: object, right: object) -> float:
    first = set(part for part in _text(left).lower().replace("/", " ").split() if part)
    second = set(part for part in _text(right).lower().replace("/", " ").split() if part)
    if not first or not second:
        return 0.5
    return len(first & second) / max(len(first | second), 1)


def _weighted_quantile(items: Iterable[tuple[float, float]], quantile: float) -> float:
    values = sorted((float(value), max(float(weight), 0.0)) for value, weight in items)
    if not values:
        raise InsufficientValuationData("没有可用于计算价格分位数的样本")
    total_weight = sum(weight for _, weight in values)
    if total_weight <= 0:
        return values[len(values) // 2][0]
    threshold = clamp(quantile, 0.0, 1.0) * total_weight
    running = 0.0
    for value, weight in values:
        running += weight
        if running >= threshold:
            return value
    return values[-1][0]


def _effective_sample_size(weights: Iterable[float]) -> float:
    values = [max(float(weight), 0.0) for weight in weights]
    denominator = sum(weight * weight for weight in values)
    if denominator <= 0:
        return 0.0
    return (sum(values) ** 2) / denominator


def _source_weight(source_type: str) -> float:
    return {
        "internal_sale": 1.0,
        "internal_purchase": 0.58,
        "internal_listing": 0.38,
        "external_transaction": 0.75,
        "external_listing": 0.28,
    }.get(source_type, 0.35)


def score_comparable(profile: dict, sample: dict, as_of: date | None = None) -> dict:
    as_of = as_of or date.today()
    brand = _text(profile.get("brand")).lower()
    model = _text(profile.get("model")).lower()
    sample_brand = _text(sample.get("brand")).lower()
    sample_model = _text(sample.get("model")).lower()
    brand_match = 1.0 if brand and brand == sample_brand else 0.0
    eligible = bool(brand_match)
    if model and sample_model:
        model_match = 1.0 if model == sample_model else (0.62 if model in sample_model or sample_model in model else 0.0)
    else:
        model_match = 0.0

    target_year = _integer(profile.get("license_year") or profile.get("year"))
    sample_year = _integer(sample.get("license_year"))
    year_gap = abs(target_year - sample_year) if target_year and sample_year else None
    year_score = 0.5 if year_gap is None else math.exp(-year_gap / 2.4)

    target_mileage = _integer(profile.get("mileage_km") or profile.get("mileage"))
    sample_mileage = _integer(sample.get("mileage"))
    mileage_gap = abs(target_mileage - sample_mileage) if target_mileage is not None and sample_mileage is not None else None
    mileage_score = 0.5 if mileage_gap is None else math.exp(-mileage_gap / 60_000)

    target_condition = _condition_score(profile.get("condition_level"), profile.get("condition_summary"))
    sample_condition_summary = "；".join(
        part
        for part in (
            _text(sample.get("remark")),
            _text(sample.get("accident_level")),
            "结构件损伤" if sample.get("structural_damage") else "",
            f"{sample.get('paint_panels')} 个面做漆" if _integer(sample.get("paint_panels")) else "",
            f"{sample.get('replaced_panels')} 个覆盖件更换" if _integer(sample.get("replaced_panels")) else "",
        )
        if part
    )
    sample_condition = _condition_score(sample.get("condition_level"), sample_condition_summary)
    condition_score = 1 - min(abs(target_condition - sample_condition), 1.0)
    trim_score = _configuration_similarity(profile.get("trim"), sample.get("configuration"))

    similarity = (
        model_match * 0.34
        + brand_match * 0.16
        + year_score * 0.20
        + mileage_score * 0.14
        + condition_score * 0.10
        + trim_score * 0.06
    )
    reference_date = _text(sample.get("sale_date") or sample.get("purchase_date") or sample.get("updated_at"))
    try:
        age_days = max((as_of - date.fromisoformat(reference_date[:10])).days, 0)
    except (TypeError, ValueError):
        age_days = 730
    recency_weight = math.exp(-math.log(2) * age_days / 365)
    source_weight = _source_weight(_text(sample.get("source_type")))
    final_weight = max(similarity, 0.01) ** 2 * recency_weight * source_weight
    tier = (
        "same_model_near_year"
        if model_match == 1.0 and year_gap is not None and year_gap <= 2
        else "same_model"
        if model_match > 0
        else "same_brand"
        if brand_match
        else "all_history"
    )
    return {
        "similarity_score": round(similarity, 4),
        "time_weight": round(recency_weight, 4),
        "source_weight": source_weight,
        "weight": round(final_weight, 6),
        "tier": tier,
        "age_days": age_days,
        "year_gap": year_gap,
        "mileage_gap": mileage_gap,
        "eligible": eligible,
    }


def adjust_comparable_price(profile: dict, sample: dict) -> int:
    base = int(sample.get("reference_price_cents") or sample.get("sale_price_cents") or 0)
    if base <= 0:
        return 0
    adjustment = 0.0
    target_year = _integer(profile.get("license_year") or profile.get("year"))
    sample_year = _integer(sample.get("license_year"))
    if target_year and sample_year:
        adjustment += (target_year - sample_year) * base * 0.035
    target_mileage = _integer(profile.get("mileage_km") or profile.get("mileage"))
    sample_mileage = _integer(sample.get("mileage"))
    if target_mileage is not None and sample_mileage is not None:
        adjustment += ((sample_mileage - target_mileage) / 10_000) * base * 0.012
    sample_condition_summary = "；".join(
        part
        for part in (
            _text(sample.get("remark")),
            _text(sample.get("accident_level")),
            "结构件损伤" if sample.get("structural_damage") else "",
            f"{sample.get('paint_panels')} 个面做漆" if _integer(sample.get("paint_panels")) else "",
            f"{sample.get('replaced_panels')} 个覆盖件更换" if _integer(sample.get("replaced_panels")) else "",
        )
        if part
    )
    condition_delta = _condition_score(
        profile.get("condition_level"),
        profile.get("condition_summary"),
    ) - _condition_score(sample.get("condition_level"), sample_condition_summary)
    adjustment += condition_delta * base * 0.06
    adjustment = clamp(adjustment, -base * 0.22, base * 0.22)
    return max(int(base + adjustment), 1)


def _reconditioning_cost(profile: dict) -> int:
    explicit = _number(profile.get("expected_reconditioning_cost"))
    if explicit > 0:
        return int(explicit * 100)
    condition = _condition_score(profile.get("condition_level"), profile.get("condition_summary"))
    if profile.get("structural_damage") or _text(profile.get("accident_level")) in {"major", "structural"}:
        base = 15_000_00
    elif condition >= 0.88:
        base = 2_000_00
    elif condition >= 0.68:
        base = 3_500_00
    elif condition >= 0.42:
        base = 7_000_00
    else:
        base = 12_000_00
    paint_panels = max(_integer(profile.get("paint_panels")) or 0, 0)
    replaced_panels = max(_integer(profile.get("replaced_panels")) or 0, 0)
    return base + paint_panels * 500_00 + replaced_panels * 1_000_00


def _tier_quality(tier: str) -> float:
    return {
        "same_model_near_year": 1.0,
        "same_model": 0.78,
        "same_brand": 0.52,
        "all_history": 0.28,
    }.get(tier, 0.2)


def _confidence_level(score: float) -> tuple[str, str]:
    if score >= 0.75:
        return "high", "高"
    if score >= 0.48:
        return "medium", "中"
    return "low", "低"


def estimate_vehicle_value(
    profile: dict,
    samples: list[dict],
    *,
    daily_capital_rate: float = 0.0002,
    inventory_count: int = 0,
    target_profit_rate: float = DEFAULT_TARGET_MARGIN,
    minimum_profit_rate: float = DEFAULT_MINIMUM_MARGIN,
    max_purchase_budget_cents: int = 0,
    as_of: date | None = None,
) -> dict:
    as_of = as_of or date.today()
    prepared = []
    for sample in samples:
        if int(sample.get("reference_price_cents") or 0) <= 0:
            continue
        metrics = score_comparable(profile, sample, as_of=as_of)
        adjusted = adjust_comparable_price(profile, sample)
        if adjusted <= 0 or not metrics["eligible"] or metrics["similarity_score"] < 0.16:
            continue
        prepared.append({**sample, **metrics, "adjusted_price_cents": adjusted})
    if not prepared:
        raise InsufficientValuationData("门店尚无可用于估价的历史成交或在售参考，请先积累数据或接入授权行情")

    tier_order = ("same_model_near_year", "same_model", "same_brand", "all_history")
    selected_tier = "all_history"
    selected = prepared
    for index, tier in enumerate(tier_order):
        tier_items = [item for item in prepared if item["tier"] in tier_order[: index + 1]]
        minimum = 2 if tier == "same_model_near_year" else 3
        if len(tier_items) >= minimum:
            selected_tier = tier
            selected = tier_items
            break
    selected.sort(key=lambda item: (item["weight"], item["similarity_score"]), reverse=True)
    selected = selected[:20]

    unweighted_median = _weighted_quantile(
        [(item["adjusted_price_cents"], 1.0) for item in selected],
        0.5,
    )
    if len(selected) >= 4:
        lower, upper = unweighted_median * 0.58, unweighted_median * 1.48
        filtered = [item for item in selected if lower <= item["adjusted_price_cents"] <= upper]
        if len(filtered) >= 2:
            selected = filtered

    price_items = [(item["adjusted_price_cents"], item["weight"]) for item in selected]
    retail_p25 = int(_weighted_quantile(price_items, 0.25))
    retail_p50 = int(_weighted_quantile(price_items, 0.50))
    retail_p75 = int(_weighted_quantile(price_items, 0.75))
    if retail_p25 == retail_p75:
        retail_p25 = int(retail_p50 * 0.96)
        retail_p75 = int(retail_p50 * 1.04)

    weights = [item["weight"] for item in selected]
    effective_sample_size = _effective_sample_size(weights)
    latest_age = min(item["age_days"] for item in selected)
    source_types = {item["source_type"] for item in selected}
    only_listing = all("listing" in source for source in source_types)
    profile_fields = ("brand", "model", "license_year", "mileage_km", "condition_summary", "city")
    completeness = sum(
        profile.get(field) not in (None, "", "unknown", "未知") for field in profile_fields
    ) / len(profile_fields)
    confidence_score = (
        min(effective_sample_size / 8, 1) * 0.45
        + _tier_quality(selected_tier) * 0.28
        + max(0.0, 1 - latest_age / 730) * 0.17
        + completeness * 0.10
    )
    if only_listing:
        confidence_score = min(confidence_score, 0.45)
    if profile.get("structural_damage") or _text(profile.get("accident_level")) in {"major", "structural"}:
        confidence_score = min(confidence_score, 0.35)
    confidence_score = round(clamp(confidence_score, 0.05, 0.95), 2)
    confidence, confidence_label = _confidence_level(confidence_score)

    historical_day_weights = [
        (inventory_days(item.get("purchase_date"), item.get("sale_date")), item["weight"])
        for item in selected
        if item.get("purchase_date") and item.get("sale_date")
    ]
    expected_inventory_days = (
        sum(days * weight for days, weight in historical_day_weights)
        / max(sum(weight for _, weight in historical_day_weights), 0.0001)
        if historical_day_weights
        else 60.0
    )
    expected_inventory_days = round(clamp(expected_inventory_days + inventory_count * 2, 20, 120), 1)
    fast_sales = sum(days <= 30 for days, _ in historical_day_weights)
    sale_probability_30d = round((fast_sales + 2.5) / (len(historical_day_weights) + 5), 4)

    reconditioning = _reconditioning_cost(profile)
    selling_cost = int(max(_number(profile.get("expected_selling_cost"), 1_500), 0) * 100)
    configured_target_margin = clamp(target_profit_rate, minimum_profit_rate, 0.30)
    requested_margin = _number(profile.get("target_profit_rate"), configured_target_margin)
    target_margin = clamp(max(requested_margin, configured_target_margin), minimum_profit_rate, 0.30)
    minimum_margin = clamp(minimum_profit_rate, 0.01, target_margin)
    risk_rate = 0.012 if confidence == "high" else 0.022 if confidence == "medium" else 0.04
    risk_reserve = int(retail_p50 * risk_rate + max(inventory_count - 1, 0) * 500_00)
    capital_factor = max(daily_capital_rate, 0) * expected_inventory_days
    opening_purchase = (retail_p25 - reconditioning - selling_cost - risk_reserve) / (
        1 + capital_factor + target_margin
    )
    target_purchase = (retail_p50 - reconditioning - selling_cost - risk_reserve) / (
        1 + capital_factor + target_margin
    )
    optimism_limit = 0.08 if confidence == "high" else 0.05 if confidence == "medium" else 0.02
    controlled_optimistic_retail = min(retail_p75, int(retail_p50 * (1 + optimism_limit)))
    ceiling_purchase = (controlled_optimistic_retail - reconditioning - selling_cost - risk_reserve) / (
        1 + capital_factor + minimum_margin
    )
    opening_price = _round_money(opening_purchase)
    target_purchase = _round_money(target_purchase)
    ceiling_purchase = max(_round_money(ceiling_purchase), target_purchase)
    opening_price = min(opening_price, target_purchase)
    if max_purchase_budget_cents > 0:
        ceiling_purchase = min(ceiling_purchase, max_purchase_budget_cents)
        target_purchase = min(target_purchase, ceiling_purchase)
        opening_price = min(opening_price, target_purchase)
    capital_cost = int(target_purchase * capital_factor)
    expected_profit = retail_p50 - target_purchase - reconditioning - selling_cost - capital_cost
    expected_profit_rate = round(expected_profit / target_purchase, 4) if target_purchase > 0 else 0.0

    external_connected = any(source.startswith("external_") for source in source_types)
    warnings = [
        "已使用外部公开样本快照；快照不代表实时、完整市场行情"
        if external_connected
        else "当前结果仅基于门店内部数据，未接入实时外部行情"
    ]
    if confidence == "low":
        warnings.append("有效样本不足，价格区间应作为询价起点，不应直接作为成交授权")
    if only_listing:
        warnings.append("当前证据主要是挂牌价，挂牌价不等于真实成交价")
    if profile.get("structural_damage") or _text(profile.get("accident_level")) in {"major", "structural"}:
        warnings.append("存在结构事故风险，绝对上限须在人工检测通过后才可生效")
    if requested_margin < configured_target_margin:
        warnings.append(
            f"用户提出的利润率低于系统目标，已按管理员目标利润率 {configured_target_margin:.0%} 计算"
        )
    if max_purchase_budget_cents > 0 and ceiling_purchase >= max_purchase_budget_cents:
        warnings.append("绝对上限已受到管理员设置的单车资金上限约束")
    if not profile.get("city"):
        warnings.append("未提供交易地区，尚未计算区域价差")

    reasons = [
        f"本次使用 {len(selected)} 条可比记录，有效样本量 {effective_sample_size:.1f}",
        f"主要检索层级为 {selected_tier}，最新样本距今 {latest_age} 天",
        f"建议开价使用保守零售价 P25，目标价使用 P50，绝对上限使用受控的偏乐观价格",
        f"按预计整备 {cents_to_yuan(reconditioning):,.0f} 元、销售成本 {cents_to_yuan(selling_cost):,.0f} 元和目标利润率 {target_margin:.0%} 倒推",
    ]
    if inventory_count:
        reasons.append(f"当前存在 {inventory_count} 辆同车型或同品牌在库车，已计入库存压力")

    comparable_output = []
    for item in selected[:10]:
        comparable_output.append(
            {
                "car_id": item.get("car_id"),
                "source_type": item.get("source_type"),
                "brand": item.get("brand"),
                "model": item.get("model"),
                "license_year": item.get("license_year"),
                "mileage": item.get("mileage"),
                "condition_level": item.get("condition_level"),
                "purchase_date": item.get("purchase_date"),
                "sale_date": item.get("sale_date"),
                "reference_price": cents_to_yuan(item.get("reference_price_cents")),
                "adjusted_price": cents_to_yuan(item.get("adjusted_price_cents")),
                "similarity_score": item.get("similarity_score"),
                "weight": item.get("weight"),
                "tier": item.get("tier"),
            }
        )

    return {
        "engine_version": ENGINE_VERSION,
        "vehicle_profile": profile,
        "pricing": {
            "suggested_open_price": cents_to_yuan(opening_price),
            "target_purchase_price": cents_to_yuan(target_purchase),
            "absolute_ceiling_price": cents_to_yuan(ceiling_purchase),
            "retail_p25": cents_to_yuan(retail_p25),
            "retail_p50": cents_to_yuan(retail_p50),
            "retail_p75": cents_to_yuan(retail_p75),
        },
        "economics": {
            "expected_reconditioning_cost": cents_to_yuan(reconditioning),
            "expected_selling_cost": cents_to_yuan(selling_cost),
            "risk_reserve": cents_to_yuan(risk_reserve),
            "expected_capital_cost": cents_to_yuan(capital_cost),
            "expected_inventory_days": expected_inventory_days,
            "expected_profit": cents_to_yuan(expected_profit),
            "expected_profit_rate": expected_profit_rate,
            "target_profit_rate": target_margin,
            "sale_probability_30d": sale_probability_30d,
        },
        "evidence": {
            "sample_count": len(selected),
            "exact_samples": sum(item["tier"] == "same_model_near_year" for item in selected),
            "related_samples": sum(item["tier"] != "same_model_near_year" for item in selected),
            "effective_sample_size": round(effective_sample_size, 2),
            "retrieval_tier": selected_tier,
            "latest_sample_age_days": latest_age,
            "source_types": sorted(source_types),
            "external_market_connected": external_connected,
            "inventory_count": inventory_count,
        },
        "confidence": {
            "level": confidence,
            "label": confidence_label,
            "score": confidence_score,
        },
        "reasons": reasons,
        "warnings": warnings,
        "comparables": comparable_output,
        "_cents": {
            "suggested_open_price": opening_price,
            "target_purchase_price": target_purchase,
            "absolute_ceiling_price": ceiling_purchase,
            "retail_p25": retail_p25,
            "retail_p50": retail_p50,
            "retail_p75": retail_p75,
            "expected_profit": expected_profit,
        },
    }
