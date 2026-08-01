from __future__ import annotations

import json
import sqlite3
from collections import Counter
from datetime import date
from urllib.parse import urlparse

from .core import cents_to_yuan, clean_text, now_iso, yuan_to_cents


MARKET_SOURCE_TYPES = {"external_listing", "external_transaction"}


def _safe_source_url(value: object) -> str:
    url = clean_text(value)
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("市场样本来源地址必须是 HTTP 或 HTTPS 链接")
    return url


def _optional_int(value: object) -> int | None:
    if value in (None, ""):
        return None
    return int(float(value))


def normalize_market_record(record: dict) -> dict:
    source_name = clean_text(record.get("source_name"))
    external_id = clean_text(record.get("external_id"))
    source_type = clean_text(record.get("source_type"))
    brand = clean_text(record.get("brand"))
    model = clean_text(record.get("model"))
    if not all((source_name, external_id, brand, model)):
        raise ValueError("市场样本必须包含来源、外部编号、品牌和车型")
    if source_type not in MARKET_SOURCE_TYPES:
        raise ValueError("市场样本类型必须是 external_listing 或 external_transaction")

    license_year = _optional_int(record.get("license_year"))
    if license_year is not None and not 1900 <= license_year <= date.today().year + 1:
        raise ValueError("市场样本上牌年份超出有效范围")
    mileage_km = _optional_int(record.get("mileage_km"))
    if mileage_km is not None and not 0 <= mileage_km <= 2_000_000:
        raise ValueError("市场样本里程超出有效范围")
    price_cents = yuan_to_cents(record.get("price_yuan"))
    if price_cents <= 0:
        raise ValueError("市场样本价格必须大于 0")
    days_to_sell = _optional_int(record.get("days_to_sell"))
    if days_to_sell is not None and not 0 <= days_to_sell <= 5_000:
        raise ValueError("市场样本售出天数超出有效范围")

    raw_value = record.get("raw_json")
    if isinstance(raw_value, str):
        try:
            raw_value = json.loads(raw_value) if raw_value else {}
        except json.JSONDecodeError as exc:
            raise ValueError("市场样本原始快照不是有效 JSON") from exc
    return {
        "source_name": source_name,
        "external_id": external_id,
        "source_type": source_type,
        "brand": brand,
        "model": model,
        "trim": clean_text(record.get("trim")),
        "registration_date": clean_text(record.get("registration_date")),
        "license_year": license_year,
        "mileage_km": mileage_km,
        "city": clean_text(record.get("city")),
        "price_cents": price_cents,
        "published_date": clean_text(record.get("published_date")),
        "observed_at": clean_text(record.get("observed_at")) or now_iso(),
        "days_to_sell": days_to_sell,
        "source_url": _safe_source_url(record.get("source_url")),
        "source_license": clean_text(record.get("source_license")),
        "is_anonymized": 1 if str(record.get("is_anonymized") or "").lower() in {"1", "true", "yes"} else 0,
        "raw_json": json.dumps(raw_value or {}, ensure_ascii=False, separators=(",", ":")),
    }


def upsert_market_records(conn: sqlite3.Connection, records: list[dict]) -> dict:
    inserted = 0
    updated = 0
    now = now_iso()
    for source in records:
        record = normalize_market_record(source)
        exists = conn.execute(
            "SELECT id FROM market_listing WHERE source_name=? AND external_id=?",
            (record["source_name"], record["external_id"]),
        ).fetchone()
        conn.execute(
            """
            INSERT INTO market_listing (
                source_name, external_id, source_type, brand, model, trim,
                registration_date, license_year, mileage_km, city, price_cents,
                published_date, observed_at, days_to_sell, source_url,
                source_license, is_anonymized, raw_json, created_at, updated_at
            ) VALUES (
                :source_name, :external_id, :source_type, :brand, :model, :trim,
                :registration_date, :license_year, :mileage_km, :city, :price_cents,
                :published_date, :observed_at, :days_to_sell, :source_url,
                :source_license, :is_anonymized, :raw_json, :created_at, :updated_at
            )
            ON CONFLICT(source_name, external_id) DO UPDATE SET
                source_type=excluded.source_type,
                brand=excluded.brand,
                model=excluded.model,
                trim=excluded.trim,
                registration_date=excluded.registration_date,
                license_year=excluded.license_year,
                mileage_km=excluded.mileage_km,
                city=excluded.city,
                price_cents=excluded.price_cents,
                published_date=excluded.published_date,
                observed_at=excluded.observed_at,
                days_to_sell=excluded.days_to_sell,
                source_url=excluded.source_url,
                source_license=excluded.source_license,
                is_anonymized=excluded.is_anonymized,
                raw_json=excluded.raw_json,
                updated_at=excluded.updated_at
            """,
            {**record, "created_at": now, "updated_at": now},
        )
        if exists:
            updated += 1
        else:
            inserted += 1
    return {"total": len(records), "inserted": inserted, "updated": updated}


def list_market_records(
    conn: sqlite3.Connection,
    *,
    brand: str = "",
    model: str = "",
    source_name: str = "",
    limit: int = 100,
) -> dict:
    conditions = []
    params: list[object] = []
    if clean_text(brand):
        conditions.append("lower(brand) LIKE lower(?)")
        params.append(f"%{clean_text(brand)}%")
    if clean_text(model):
        conditions.append("lower(model) LIKE lower(?)")
        params.append(f"%{clean_text(model)}%")
    if clean_text(source_name):
        conditions.append("source_name=?")
        params.append(clean_text(source_name))
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    rows = conn.execute(
        f"""
        SELECT *
        FROM market_listing
        {where}
        ORDER BY is_anonymized ASC, observed_at DESC, id ASC
        LIMIT ?
        """,
        (*params, max(1, min(int(limit), 500))),
    ).fetchall()
    all_rows = conn.execute(
        """
        SELECT source_name, source_type, price_cents, is_anonymized
        FROM market_listing
        """
    ).fetchall()
    prices = [row["price_cents"] for row in all_rows if row["price_cents"] > 0]
    sources = Counter(row["source_name"] for row in all_rows)
    return {
        "items": [
            {
                "id": row["id"],
                "source_name": row["source_name"],
                "external_id": row["external_id"],
                "source_type": row["source_type"],
                "brand": row["brand"],
                "model": row["model"],
                "trim": row["trim"],
                "registration_date": row["registration_date"],
                "license_year": row["license_year"],
                "mileage_km": row["mileage_km"],
                "city": row["city"],
                "price": cents_to_yuan(row["price_cents"]),
                "published_date": row["published_date"],
                "observed_at": row["observed_at"],
                "days_to_sell": row["days_to_sell"],
                "source_url": row["source_url"],
                "source_license": row["source_license"],
                "is_anonymized": bool(row["is_anonymized"]),
            }
            for row in rows
        ],
        "summary": {
            "count": len(all_rows),
            "transaction_count": sum(row["source_type"] == "external_transaction" for row in all_rows),
            "listing_count": sum(row["source_type"] == "external_listing" for row in all_rows),
            "anonymized_count": sum(bool(row["is_anonymized"]) for row in all_rows),
            "named_count": sum(not bool(row["is_anonymized"]) for row in all_rows),
            "average_price": cents_to_yuan(round(sum(prices) / len(prices))) if prices else 0,
            "minimum_price": cents_to_yuan(min(prices)) if prices else 0,
            "maximum_price": cents_to_yuan(max(prices)) if prices else 0,
            "sources": [{"name": name, "count": count} for name, count in sorted(sources.items())],
        },
    }
