from __future__ import annotations

import argparse
import os

import uvicorn

from .app import init_db


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="车管家 FastAPI 服务")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    parser.add_argument("--reload", action="store_true")
    parser.add_argument("--init-only", action="store_true")
    args = parser.parse_args(argv)

    init_db()
    if args.init_only:
        return 0
    uvicorn.run("car_manager.fastapi_app:app", host=args.host, port=args.port, reload=args.reload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
