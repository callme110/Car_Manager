from __future__ import annotations

import argparse
import csv
import io
import json
import random
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from zipfile import ZipFile

from car_manager import app
from car_manager.market import upsert_market_records


ROOT = Path(__file__).resolve().parent.parent
TIANCHI_CSV = ROOT / "data" / "market_samples_tianchi.csv"
GUAZI_CSV = ROOT / "data" / "market_samples_guazi.csv"
TIANCHI_URL = "https://tianchi.aliyun.com/competition/entrance/231784/information"
KAGGLE_MIRROR = "https://www.kaggle.com/datasets/rexinshiminxiaozhou/used-car-price-prediction"


def _date_text(value: str) -> str:
    digits = str(value or "").strip()
    if len(digits) != 8 or not digits.isdigit():
        return digits
    try:
        return date(int(digits[:4]), int(digits[4:6]), int(digits[6:8])).isoformat()
    except ValueError:
        return digits


def _iter_train_rows(zip_path: Path):
    with ZipFile(zip_path) as archive, archive.open("data/train.csv") as raw:
        text = io.TextIOWrapper(raw, encoding="utf-8", newline="")
        yield from csv.DictReader(text, delimiter=" ", skipinitialspace=True)


def _valid_row(row: dict) -> bool:
    try:
        year = int(str(row["regDate"])[:4])
        price = int(row["price"])
        mileage = float(row["kilometer"])
        return (
            row.get("model") not in (None, "", "nan")
            and 1990 <= year <= 2026
            and 0 < price <= 1_000_000
            and 0 <= mileage <= 200
        )
    except (KeyError, TypeError, ValueError):
        return False


def build_tianchi_snapshot(zip_path: Path, output_path: Path, count: int = 94) -> None:
    brand_counts = Counter(
        row["brand"] for row in _iter_train_rows(zip_path) if _valid_row(row)
    )
    selected_brands = {brand for brand, _ in brand_counts.most_common(12)}
    reservoirs: dict[str, list[dict]] = defaultdict(list)
    seen = Counter()
    randomizer = random.Random(20260731)
    per_brand = 8
    for row in _iter_train_rows(zip_path):
        brand = row.get("brand")
        if brand not in selected_brands or not _valid_row(row):
            continue
        seen[brand] += 1
        bucket = reservoirs[brand]
        if len(bucket) < per_brand:
            bucket.append(dict(row))
        else:
            index = randomizer.randrange(seen[brand])
            if index < per_brand:
                bucket[index] = dict(row)

    selected = sorted(
        (row for bucket in reservoirs.values() for row in bucket),
        key=lambda row: (int(row["brand"]), int(row["SaleID"])),
    )[:count]
    if len(selected) != count:
        raise RuntimeError(f"只抽取到 {len(selected)} 条有效记录，目标为 {count} 条")

    fields = [
        "source_name",
        "external_id",
        "source_type",
        "brand",
        "model",
        "trim",
        "registration_date",
        "license_year",
        "mileage_km",
        "city",
        "price_yuan",
        "published_date",
        "observed_at",
        "days_to_sell",
        "source_url",
        "source_license",
        "is_anonymized",
        "raw_json",
    ]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for row in selected:
            model_code = str(int(float(row["model"])))
            brand_code = str(int(row["brand"]))
            published_date = _date_text(row["creatDate"])
            writer.writerow(
                {
                    "source_name": "阿里云天池二手车交易数据",
                    "external_id": f"tianchi-sale-{row['SaleID']}",
                    "source_type": "external_transaction",
                    "brand": f"脱敏品牌 #{brand_code}",
                    "model": f"脱敏车型 #{model_code}",
                    "trim": (
                        f"车身类型#{row['bodyType']} / 燃料#{row['fuelType']} / "
                        f"变速箱#{row['gearbox']} / 功率{row['power']}"
                    ),
                    "registration_date": _date_text(row["regDate"]),
                    "license_year": str(row["regDate"])[:4],
                    "mileage_km": int(float(row["kilometer"]) * 10_000),
                    "city": f"地区编码 #{row['regionCode']}",
                    "price_yuan": row["price"],
                    "published_date": published_date,
                    "observed_at": published_date,
                    "days_to_sell": "",
                    "source_url": TIANCHI_URL,
                    "source_license": "Apache-2.0（Kaggle 镜像元数据）",
                    "is_anonymized": 1,
                    "raw_json": json.dumps(
                        {
                            **row,
                            "dataset_url": TIANCHI_URL,
                            "mirror_url": KAGGLE_MIRROR,
                            "kilometer_unit": "万公里",
                        },
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                }
            )


def read_records(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def main() -> None:
    parser = argparse.ArgumentParser(description="构建并导入真实外部二手车测试样本")
    parser.add_argument("--source-zip", type=Path, help="阿里云天池 data.zip 路径")
    parser.add_argument("--db", type=Path, help="目标 SQLite 数据库路径")
    parser.add_argument("--count", type=int, default=94, help="天池抽样条数，默认 94")
    args = parser.parse_args()

    if args.source_zip:
        build_tianchi_snapshot(args.source_zip, TIANCHI_CSV, args.count)
    if not TIANCHI_CSV.exists():
        raise SystemExit("缺少天池样本快照，请先传入 --source-zip 构建")
    if args.db:
        app.DB_PATH = args.db.resolve()
    app.init_db()
    records = read_records(TIANCHI_CSV) + read_records(GUAZI_CSV)
    with app.connect_db() as conn:
        result = upsert_market_records(conn, records)
    print(
        f"外部市场样本导入完成：共 {result['total']} 条，"
        f"新增 {result['inserted']} 条，更新 {result['updated']} 条。"
    )


if __name__ == "__main__":
    main()
