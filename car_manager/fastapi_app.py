from __future__ import annotations

import os
import re
import secrets
import sqlite3
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from . import app as domain
from .agent import (
    agent_status,
    archive_conversation,
    create_conversation,
    get_conversation,
    list_conversations,
    process_agent_message,
    record_valuation_feedback,
    save_valuation_draft,
)
from .core import UNSOLD_STATUSES, cents_to_yuan, clean_text, now_iso, yuan_to_cents
from .market import list_market_records


WEB_DIST = Path(__file__).resolve().parent / "web_dist"
LEGACY_STATIC = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    domain.init_db()
    yield


app = FastAPI(
    title="车管家 API",
    description="二手车门店经营管理与 AI 收车估价接口",
    version="2.0.0",
    docs_url="/api/docs",
    redoc_url=None,
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
)


def query_dict(request: Request) -> dict[str, list[str]]:
    result: dict[str, list[str]] = defaultdict(list)
    for key, value in request.query_params.multi_items():
        result[key].append(value)
    return dict(result)


def current_user(request: Request) -> dict[str, Any]:
    username = domain.verify_session(request.cookies.get(domain.SESSION_COOKIE))
    if not username:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "未登录或会话已过期")
    with domain.connect_db() as conn:
        return domain.get_user(conn, username)


def authorize(user: dict[str, Any], module: str | None = None, permission: str = "read") -> None:
    if module:
        domain.require_module(user, module)
    domain.require_permission(user, permission)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: https:; connect-src 'self'; frame-ancestors 'none'; "
        "base-uri 'none'; form-action 'self'"
    )
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(ValueError)
async def value_error_handler(_request: Request, exc: ValueError):
    return JSONResponse({"error": str(exc)}, status_code=status.HTTP_400_BAD_REQUEST)


@app.exception_handler(PermissionError)
async def permission_error_handler(_request: Request, exc: PermissionError):
    return JSONResponse({"error": str(exc)}, status_code=status.HTTP_403_FORBIDDEN)


@app.exception_handler(domain.ConflictError)
async def conflict_error_handler(_request: Request, exc: domain.ConflictError):
    return JSONResponse({"error": str(exc)}, status_code=status.HTTP_409_CONFLICT)


@app.exception_handler(KeyError)
async def key_error_handler(_request: Request, exc: KeyError):
    return JSONResponse({"error": str(exc).strip("'")}, status_code=status.HTTP_404_NOT_FOUND)


@app.exception_handler(sqlite3.IntegrityError)
async def integrity_error_handler(_request: Request, exc: sqlite3.IntegrityError):
    return JSONResponse({"error": f"数据冲突或重复：{exc}"}, status_code=status.HTTP_409_CONFLICT)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request: Request, exc: RequestValidationError):
    return JSONResponse({"error": "请求参数格式不正确", "details": exc.errors()}, status_code=422)


@app.exception_handler(HTTPException)
async def http_error_handler(_request: Request, exc: HTTPException):
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code, headers=exc.headers)


@app.get("/health/live", include_in_schema=False)
def health_live():
    return {"status": "ok"}


@app.get("/health/ready", include_in_schema=False)
def health_ready():
    with domain.connect_db() as conn:
        conn.execute("SELECT 1").fetchone()
    if not (WEB_DIST / "index.html").is_file():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "前端构建产物不存在")
    return {"status": "ready", "database": "ok", "frontend": "ok"}


@app.post("/api/login")
def login(payload: dict[str, Any], request: Request, response: Response):
    client_ip = request.client.host if request.client else "unknown"
    if not domain.login_is_allowed(client_ip):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "登录失败次数过多，请 10 分钟后再试")
    username = clean_text(payload.get("username"))
    password = str(payload.get("password") or "")
    with domain.connect_db() as conn:
        row = conn.execute(
            "SELECT username, password_hash, role FROM users WHERE username=?", (username,)
        ).fetchone()
        if row is None or not domain.verify_password(password, row["password_hash"]):
            domain.record_login_failure(client_ip)
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "用户名或密码错误")
        domain.DEFAULT_PASSWORD_STATUS[row["password_hash"]] = password == "admin123456"
        domain.log_audit(conn, row["username"], "登录", "会话")
        user = domain.get_user(conn, row["username"])
    domain.clear_login_failures(client_ip)
    response.set_cookie(
        domain.SESSION_COOKIE,
        domain.sign_session(user["username"]),
        max_age=domain.SESSION_SECONDS,
        httponly=True,
        samesite="lax",
        secure=os.environ.get("COOKIE_SECURE") == "1" or request.headers.get("x-forwarded-proto") == "https",
        path="/",
    )
    return domain.user_access_payload(user)


@app.get("/api/session")
def get_session(user: dict[str, Any] = Depends(current_user)):
    return {"authenticated": True, **domain.user_access_payload(user)}


@app.delete("/api/session")
def delete_session(response: Response):
    response.delete_cookie(domain.SESSION_COOKIE, path="/")
    return {"ok": True}


@app.get("/api/meta")
def meta(user: dict[str, Any] = Depends(current_user)):
    authorize(user)
    with domain.connect_db() as conn:
        return {
            "statuses": domain.CAR_STATUSES,
            "cost_types": domain.COST_TYPES,
            "price_segments": [segment.label for segment in domain.PRICE_SEGMENTS],
            "roles": domain.ROLE_LABELS,
            "settings": domain.get_settings(conn) if domain.has_module(user, "system") else {},
            "agent": agent_status(),
            "user": domain.user_access_payload(user),
        }


@app.get("/api/dashboard")
def get_dashboard(user: dict[str, Any] = Depends(current_user)):
    authorize(user, "dashboard")
    with domain.connect_db() as conn:
        return domain.dashboard(conn)


@app.get("/api/inventory")
def get_inventory(request: Request, user: dict[str, Any] = Depends(current_user)):
    authorize(user, "inventory")
    query = query_dict(request)
    with domain.connect_db() as conn:
        cars = [car for car in domain.serialized_cars(conn) if car["status"] in UNSOLD_STATUSES]
        cars = domain.filter_cars(cars, query)
        risk = clean_text(domain.first(query, "risk"))
        if risk:
            cars = [car for car in cars if car["risk_level"] == risk]
        warning_settings = domain.get_settings(conn)
        return {
            "items": [domain.project_car_for_user(car, user) for car in cars],
            "summary": domain.project_inventory_summary_for_user(domain.inventory_summary(conn), user),
            "settings": {
                "inventory_warning_days": warning_settings["inventory_warning_days"],
                "inventory_critical_days": warning_settings["inventory_critical_days"],
            },
        }


@app.put("/api/inventory/{car_id}")
def put_inventory(car_id: int, payload: dict[str, Any], user: dict[str, Any] = Depends(current_user)):
    authorize(user, "inventory", "write")
    with domain.connect_db() as conn:
        return domain.project_car_for_user(domain.update_inventory(conn, car_id, payload, user["username"]), user)


@app.get("/api/cars")
def get_cars(request: Request, user: dict[str, Any] = Depends(current_user)):
    authorize(user, "cars")
    with domain.connect_db() as conn:
        cars = domain.serialized_cars(conn)
        if user.get("role") != "admin":
            cars = [car for car in cars if car["status"] in UNSOLD_STATUSES]
        return {"items": [domain.project_car_for_user(car, user) for car in domain.filter_cars(cars, query_dict(request))]}


@app.post("/api/cars", status_code=status.HTTP_201_CREATED)
def post_car(payload: dict[str, Any], user: dict[str, Any] = Depends(current_user)):
    authorize(user, "cars", "write")
    with domain.connect_db() as conn:
        return domain.project_car_for_user(domain.create_car(conn, payload, user["username"]), user)


@app.get("/api/cars/{car_id}")
def get_car(car_id: int, user: dict[str, Any] = Depends(current_user)):
    authorize(user, "cars")
    with domain.connect_db() as conn:
        item = domain.get_car(conn, car_id)
        if user.get("role") != "admin" and item["status"] not in UNSOLD_STATUSES:
            raise PermissionError("当前账号不能查看已售车辆")
        return domain.project_car_for_user(item, user)


@app.put("/api/cars/{car_id}")
def put_car(car_id: int, payload: dict[str, Any], user: dict[str, Any] = Depends(current_user)):
    authorize(user, "cars", "write")
    with domain.connect_db() as conn:
        return domain.project_car_for_user(domain.update_car(conn, car_id, payload, user["username"]), user)


@app.delete("/api/cars/{car_id}")
def delete_car(car_id: int, force: int = 0, user: dict[str, Any] = Depends(current_user)):
    authorize(user, "cars", "delete")
    with domain.connect_db() as conn:
        existing = conn.execute("SELECT car_code, brand, model FROM car_info WHERE id=?", (car_id,)).fetchone()
        if existing is None:
            raise KeyError("车辆不存在")
        related = conn.execute(
            "SELECT (SELECT COUNT(*) FROM sale_record WHERE car_id=?) + "
            "(SELECT COUNT(*) FROM car_cost WHERE car_id=?) AS total",
            (car_id, car_id),
        ).fetchone()["total"]
        if related and force != 1:
            raise domain.ConflictError("车辆存在关联销售或成本记录；确认后可执行级联删除")
        domain.log_audit(conn, user["username"], "删除", "车辆", car_id, {"car_code": existing["car_code"], "force": bool(related)})
        conn.execute("DELETE FROM car_info WHERE id=?", (car_id,))
        return {"ok": True}


@app.get("/api/cars/{car_id}/events")
def get_car_events(car_id: int, user: dict[str, Any] = Depends(current_user)):
    authorize(user, "cars")
    with domain.connect_db() as conn:
        item = domain.get_car(conn, car_id)
        if user.get("role") != "admin" and item["status"] not in UNSOLD_STATUSES:
            raise PermissionError("当前账号不能查看已售车辆轨迹")
        return {"items": domain.car_events(conn, car_id)}


@app.get("/api/cars/{car_id}/costs")
def get_car_costs(car_id: int, request: Request, user: dict[str, Any] = Depends(current_user)):
    authorize(user, "costs")
    query = {**query_dict(request), "car_id": [str(car_id)]}
    with domain.connect_db() as conn:
        return {"items": domain.list_costs(conn, query)}


@app.post("/api/cars/{car_id}/costs", status_code=status.HTTP_201_CREATED)
def post_car_cost(car_id: int, payload: dict[str, Any], user: dict[str, Any] = Depends(current_user)):
    authorize(user, "costs", "write")
    with domain.connect_db() as conn:
        return domain.create_cost(conn, car_id, payload, user["username"])


@app.get("/api/costs")
def get_costs(request: Request, user: dict[str, Any] = Depends(current_user)):
    authorize(user, "costs")
    with domain.connect_db() as conn:
        items = domain.list_costs(conn, query_dict(request))
        total = sum(yuan_to_cents(item["cost_amount"]) for item in items)
        return {"items": items, "total_amount": cents_to_yuan(total)}


@app.put("/api/costs/{cost_id}")
def put_cost(cost_id: int, payload: dict[str, Any], user: dict[str, Any] = Depends(current_user)):
    authorize(user, "costs", "write")
    with domain.connect_db() as conn:
        return domain.update_cost(conn, cost_id, payload, user["username"])


@app.delete("/api/costs/{cost_id}")
def delete_cost(cost_id: int, user: dict[str, Any] = Depends(current_user)):
    authorize(user, "costs", "delete")
    with domain.connect_db() as conn:
        existing = conn.execute("SELECT car_id, cost_type FROM car_cost WHERE id=?", (cost_id,)).fetchone()
        if existing is None:
            raise KeyError("成本记录不存在")
        domain.log_audit(conn, user["username"], "删除", "成本", cost_id, {"car_id": existing["car_id"], "cost_type": existing["cost_type"]})
        conn.execute("DELETE FROM car_cost WHERE id=?", (cost_id,))
        return {"ok": True}


@app.get("/api/sales")
def get_sales(request: Request, user: dict[str, Any] = Depends(current_user)):
    authorize(user, "sales")
    with domain.connect_db() as conn:
        sales = domain.filter_sales([domain.serialize_sale(row) for row in domain.sale_rows(conn)], query_dict(request))
        total_profit = sum(yuan_to_cents(sale["net_profit"]) for sale in sales)
        return {"items": sales, "total_profit": cents_to_yuan(total_profit)}


@app.post("/api/sales", status_code=status.HTTP_201_CREATED)
def post_sale(payload: dict[str, Any], user: dict[str, Any] = Depends(current_user)):
    authorize(user, "sales", "write")
    with domain.connect_db() as conn:
        return domain.create_sale(conn, payload, user["username"])


@app.get("/api/sales/{sale_id}")
def get_sale(sale_id: int, user: dict[str, Any] = Depends(current_user)):
    authorize(user, "sales")
    with domain.connect_db() as conn:
        return domain.get_sale(conn, sale_id)


@app.put("/api/sales/{sale_id}")
def put_sale(sale_id: int, payload: dict[str, Any], user: dict[str, Any] = Depends(current_user)):
    authorize(user, "sales", "write")
    with domain.connect_db() as conn:
        return domain.update_sale(conn, sale_id, payload, user["username"])


@app.delete("/api/sales/{sale_id}")
def delete_sale(sale_id: int, user: dict[str, Any] = Depends(current_user)):
    authorize(user, "sales", "delete")
    with domain.connect_db() as conn:
        row = conn.execute("SELECT car_id, sale_date FROM sale_record WHERE id=?", (sale_id,)).fetchone()
        if row:
            conn.execute("DELETE FROM sale_record WHERE id=?", (sale_id,))
            conn.execute("UPDATE car_info SET status='在售', updated_at=? WHERE id=?", (now_iso(), row["car_id"]))
            domain.add_car_event(conn, row["car_id"], "撤销销售", user["username"], "已售出", "在售", "", row["sale_date"])
            domain.log_audit(conn, user["username"], "删除", "销售", sale_id, {"car_id": row["car_id"]})
        return {"ok": True}


@app.get("/api/stats/monthly")
def stats_monthly(year: int | None = None, user: dict[str, Any] = Depends(current_user)):
    authorize(user, "stats")
    with domain.connect_db() as conn:
        return {"items": domain.monthly_statistics(conn, year or date.today().year)}


@app.get("/api/stats/model")
def stats_model(model: str = "", user: dict[str, Any] = Depends(current_user)):
    authorize(user, "stats")
    with domain.connect_db() as conn:
        return {"items": domain.group_model_history(conn, model)}


@app.get("/api/stats/segments")
def stats_segments(user: dict[str, Any] = Depends(current_user)):
    authorize(user, "stats")
    with domain.connect_db() as conn:
        return {"items": domain.segment_statistics(conn)}


@app.get("/api/stats/brands")
def stats_brands(user: dict[str, Any] = Depends(current_user)):
    authorize(user, "stats")
    with domain.connect_db() as conn:
        return {"items": domain.brand_statistics(conn)}


@app.get("/api/predictions/cars")
def predictions_cars(user: dict[str, Any] = Depends(current_user)):
    authorize(user, "stats")
    with domain.connect_db() as conn:
        return {"items": domain.car_predictions(conn)}


@app.post("/api/predictions/candidate")
def predictions_candidate(payload: dict[str, Any], user: dict[str, Any] = Depends(current_user)):
    authorize(user, "agent", "write")
    with domain.connect_db() as conn:
        return domain.candidate_prediction(conn, payload)


@app.get("/api/agent/status")
def get_agent_status(user: dict[str, Any] = Depends(current_user)):
    authorize(user, "agent")
    return agent_status()


@app.get("/api/market/listings")
def market_listings(
    brand: str = "", model: str = "", source: str = "", limit: int = 100,
    user: dict[str, Any] = Depends(current_user),
):
    authorize(user, "agent")
    with domain.connect_db() as conn:
        return list_market_records(conn, brand=brand, model=model, source_name=source, limit=limit)


@app.get("/api/agent/conversations")
def agent_conversations(limit: int = 50, user: dict[str, Any] = Depends(current_user)):
    authorize(user, "agent")
    with domain.connect_db() as conn:
        return {"items": list_conversations(conn, user["username"], limit)}


@app.post("/api/agent/conversations", status_code=status.HTTP_201_CREATED)
def post_agent_conversation(payload: dict[str, Any], user: dict[str, Any] = Depends(current_user)):
    authorize(user, "agent", "write")
    with domain.connect_db() as conn:
        item = create_conversation(conn, user["username"], clean_text(payload.get("title")))
        domain.log_audit(conn, user["username"], "创建", "Agent会话", item["id"])
        return item


@app.get("/api/agent/conversations/{conversation_id}")
def get_agent_conversation(conversation_id: int, user: dict[str, Any] = Depends(current_user)):
    authorize(user, "agent")
    with domain.connect_db() as conn:
        return get_conversation(conn, conversation_id, user["username"])


@app.delete("/api/agent/conversations/{conversation_id}")
def delete_agent_conversation(conversation_id: int, user: dict[str, Any] = Depends(current_user)):
    authorize(user, "agent", "write")
    with domain.connect_db() as conn:
        result = archive_conversation(conn, conversation_id, user["username"])
        domain.log_audit(conn, user["username"], "归档", "Agent会话", conversation_id)
        return result


@app.post("/api/agent/conversations/{conversation_id}/messages", status_code=status.HTTP_201_CREATED)
def post_agent_message(conversation_id: int, payload: dict[str, Any], user: dict[str, Any] = Depends(current_user)):
    authorize(user, "agent", "write")
    with domain.connect_db() as conn:
        result = process_agent_message(conn, conversation_id, user["username"], clean_text(payload.get("content")))
        domain.log_audit(conn, user["username"], "调用", "Agent估价", conversation_id, {
            "state": result.get("payload", {}).get("state"),
            "result_id": result.get("payload", {}).get("result_id"),
        })
        return result


@app.post("/api/agent/valuations/{result_id}/draft")
def post_agent_draft(result_id: int, user: dict[str, Any] = Depends(current_user)):
    authorize(user, "agent", "write")
    with domain.connect_db() as conn:
        draft = save_valuation_draft(conn, result_id, user["username"])
        if draft["created"]:
            domain.log_audit(conn, user["username"], "创建", "采购草稿", draft["id"], {"result_id": result_id})
        return draft


@app.post("/api/agent/valuations/{result_id}/feedback")
def post_agent_feedback(result_id: int, payload: dict[str, Any], user: dict[str, Any] = Depends(current_user)):
    authorize(user, "agent", "write")
    with domain.connect_db() as conn:
        feedback = record_valuation_feedback(conn, result_id, user["username"], payload)
        domain.log_audit(conn, user["username"], "反馈", "Agent估价", result_id, feedback)
        return feedback


@app.get("/api/settings")
def get_settings(user: dict[str, Any] = Depends(current_user)):
    authorize(user, "system")
    with domain.connect_db() as conn:
        return domain.get_settings(conn)


@app.put("/api/settings")
def put_settings(payload: dict[str, Any], user: dict[str, Any] = Depends(current_user)):
    authorize(user, "system", "settings")
    with domain.connect_db() as conn:
        settings = domain.update_settings(conn, payload)
        domain.log_audit(conn, user["username"], "更新", "系统设置", None, settings)
        return settings


@app.put("/api/account/password")
def put_password(payload: dict[str, Any], user: dict[str, Any] = Depends(current_user)):
    current_password = str(payload.get("current_password") or "")
    new_password = str(payload.get("new_password") or "")
    with domain.connect_db() as conn:
        row = conn.execute("SELECT id, password_hash FROM users WHERE username=?", (user["username"],)).fetchone()
        if row is None or not domain.verify_password(current_password, row["password_hash"]):
            raise ValueError("当前密码不正确")
        domain.validate_password_strength(new_password)
        new_hash = domain.hash_password(new_password)
        domain.DEFAULT_PASSWORD_STATUS[new_hash] = False
        conn.execute("UPDATE users SET password_hash=? WHERE id=?", (new_hash, row["id"]))
        domain.log_audit(conn, user["username"], "修改密码", "用户", row["id"])
        return {"ok": True}


@app.get("/api/users")
def get_users(user: dict[str, Any] = Depends(current_user)):
    authorize(user, "system", "users")
    with domain.connect_db() as conn:
        return {"items": domain.list_users(conn)}


@app.post("/api/users", status_code=status.HTTP_201_CREATED)
def post_user(payload: dict[str, Any], user: dict[str, Any] = Depends(current_user)):
    authorize(user, "system", "users")
    with domain.connect_db() as conn:
        return domain.create_user(conn, payload, user["username"])


@app.delete("/api/users/{user_id}")
def delete_user(user_id: int, user: dict[str, Any] = Depends(current_user)):
    authorize(user, "system", "users")
    with domain.connect_db() as conn:
        target = conn.execute("SELECT id, username, role FROM users WHERE id=?", (user_id,)).fetchone()
        if target is None:
            raise KeyError("用户不存在")
        if target["username"] == user["username"]:
            raise domain.ConflictError("不能删除当前登录账号")
        if target["role"] == "admin":
            admin_count = conn.execute("SELECT COUNT(*) FROM users WHERE role='admin'").fetchone()[0]
            if admin_count <= 1:
                raise domain.ConflictError("系统至少需要保留一名管理员")
        domain.log_audit(conn, user["username"], "删除", "用户", user_id, {"username": target["username"]})
        conn.execute("DELETE FROM users WHERE id=?", (user_id,))
        return {"ok": True}


@app.get("/api/audit")
def get_audit(limit: int = 200, user: dict[str, Any] = Depends(current_user)):
    authorize(user, "system", "settings")
    with domain.connect_db() as conn:
        return {"items": domain.list_audit_logs(conn, limit)}


@app.post("/api/uploads", status_code=status.HTTP_201_CREATED)
async def upload_file(file: UploadFile = File(...), user: dict[str, Any] = Depends(current_user)):
    authorize(user, "cars", "write")
    original_name = Path(file.filename or "").name
    extension = Path(original_name).suffix.lower()
    expected_type = domain.ALLOWED_UPLOADS.get(extension)
    if expected_type is None:
        raise ValueError("仅允许上传 JPG、PNG、WebP 或 PDF 文件")
    payload = await file.read(domain.MAX_UPLOAD_BYTES + 1)
    if not payload or len(payload) > domain.MAX_UPLOAD_BYTES:
        raise ValueError("上传文件不能为空，且单文件不能超过 8MB")
    if not domain.upload_signature_matches(extension, payload):
        raise ValueError("文件内容与扩展名不匹配")
    if file.content_type not in {expected_type, "application/octet-stream"}:
        raise ValueError("文件扩展名与内容类型不一致")
    domain.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    stored_name = f"{secrets.token_hex(16)}{extension}"
    target = (domain.UPLOAD_DIR / stored_name).resolve()
    if not target.is_relative_to(domain.UPLOAD_DIR.resolve()):
        raise ValueError("上传文件名不合法")
    target.write_bytes(payload)
    with domain.connect_db() as conn:
        domain.log_audit(conn, user["username"], "上传", "文件", None, {"name": original_name})
    return {"url": f"/api/uploads/{stored_name}", "original_name": original_name, "size": len(payload), "content_type": expected_type}


@app.get("/api/uploads/{filename}")
def get_upload(filename: str, user: dict[str, Any] = Depends(current_user)):
    authorize(user, "cars")
    if not re.fullmatch(r"[a-f0-9]{32}\.(?:jpg|jpeg|png|webp|pdf)", filename):
        raise KeyError("上传文件不存在")
    target = (domain.UPLOAD_DIR / filename).resolve()
    if not target.is_relative_to(domain.UPLOAD_DIR.resolve()) or not target.is_file():
        raise KeyError("上传文件不存在")
    return FileResponse(target, media_type=domain.ALLOWED_UPLOADS.get(target.suffix.lower()), filename=filename, content_disposition_type="inline")


def export_rows(table: str) -> tuple[list[dict[str, Any]], str]:
    with domain.connect_db() as conn:
        if table == "cars":
            return domain.serialized_cars(conn), "cars.csv"
        if table == "sales":
            return [domain.serialize_sale(row) for row in domain.sale_rows(conn)], "sales.csv"
        rows = [
            domain.serialize_cost(row)
            for row in conn.execute(
                "SELECT cc.*, c.car_code, c.brand, c.model FROM car_cost cc "
                "JOIN car_info c ON c.id = cc.car_id ORDER BY cc.cost_date DESC, cc.id DESC"
            ).fetchall()
        ]
        return rows, "costs.csv"


@app.get("/api/export/{table}")
def export_csv(table: str, user: dict[str, Any] = Depends(current_user)):
    if table == "backup":
        authorize(user, "system", "settings")
        with domain.connect_db() as conn:
            domain.log_audit(conn, user["username"], "导出", "整库备份")
            payload = domain.backup_payload(conn)
        filename = f"car-manager-backup-{date.today().isoformat()}.json"
        return JSONResponse(payload, headers={"Content-Disposition": f'attachment; filename="{filename}"'})
    if table not in {"cars", "sales", "costs"}:
        raise KeyError("导出类型不存在")
    authorize(user, table, "export")
    rows, filename = export_rows(table)
    return PlainTextResponse(
        domain.csv_response(rows), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


if LEGACY_STATIC.exists():
    app.mount("/static", StaticFiles(directory=LEGACY_STATIC), name="legacy-static")
if (WEB_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")


@app.get("/legacy", include_in_schema=False)
def legacy_ui():
    return FileResponse(LEGACY_STATIC / "index.html")


@app.get("/{path:path}", include_in_schema=False)
def vue_ui(path: str):
    if path == "api" or path.startswith("api/"):
        return JSONResponse({"error": "接口不存在"}, status_code=status.HTTP_404_NOT_FOUND)
    candidate = (WEB_DIST / path).resolve()
    if path and candidate.is_relative_to(WEB_DIST.resolve()) and candidate.is_file():
        return FileResponse(candidate)
    index = WEB_DIST / "index.html"
    if index.is_file():
        return FileResponse(index)
    return JSONResponse(
        {"error": "前端尚未构建，请在 frontend 目录执行 npm run build"},
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
    )
