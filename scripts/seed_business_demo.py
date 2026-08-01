from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from car_manager import app
from car_manager.demo_data import (
    ROOT,
    demo_summary,
    export_demo_manifest,
    reset_demo_data,
    seed_demo_data,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="生成可复现、数学一致的车管家经营模拟数据")
    parser.add_argument("--count", type=int, default=100, help="完整车辆经营案例数量，默认 100")
    parser.add_argument("--reset", action="store_true", help="仅清除并重建经营模拟数据")
    parser.add_argument("--clear-only", action="store_true", help="仅清除经营模拟数据，不重新生成")
    parser.add_argument("--as-of", type=date.fromisoformat, help="模拟截止日期，格式 YYYY-MM-DD")
    parser.add_argument("--db", type=Path, help="目标 SQLite 数据库路径")
    parser.add_argument(
        "--manifest",
        type=Path,
        default=ROOT / "data" / "business_demo_manifest.json",
        help="准确性清单输出路径",
    )
    args = parser.parse_args()

    if args.db:
        app.DB_PATH = args.db.resolve()
    app.init_db()
    with app.connect_db() as conn:
        if args.clear_only:
            removed = reset_demo_data(conn)
            print(f"已清除 {removed} 辆经营模拟车辆；真实经营数据和外部市场样本未修改。")
            print(json.dumps(demo_summary(conn), ensure_ascii=False, indent=2))
            return
        summary = seed_demo_data(
            conn,
            count=args.count,
            as_of=args.as_of,
            reset=args.reset,
        )
        export_demo_manifest(conn, args.manifest.resolve(), as_of=args.as_of)
    print("经营模拟数据已就绪：")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"准确性清单：{args.manifest.resolve()}")


if __name__ == "__main__":
    main()
