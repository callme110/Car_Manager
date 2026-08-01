from __future__ import annotations

import argparse
import base64
import csv
import email.policy
import hashlib
import hmac
import http.cookies
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import sys
from email.parser import BytesParser
from calendar import monthrange
from collections import defaultdict
from datetime import date, datetime, timedelta
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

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
from .core import (
    ACTIVE_STOCK_STATUSES,
    CAR_STATUSES,
    COST_TYPES,
    PRICE_SEGMENTS,
    RISK_STOCK_STATUSES,
    UNSOLD_STATUSES,
    cents_to_yuan,
    clamp,
    clean_text,
    inventory_risk_level,
    inventory_days,
    inventory_turnover_rate,
    moving_average,
    net_profit_cents,
    now_iso,
    parse_date,
    price_segment_from_cents,
    profit_rate,
    restock_quantity,
    saleability_score,
    smoothed_probability,
    today_iso,
    validate_cost_type,
    validate_status,
    yuan_to_cents,
)
from .market import list_market_records


ROOT_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = Path(__file__).resolve().parent / "static"
DATA_DIR = ROOT_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = Path(os.environ.get("CAR_MANAGER_DB", DATA_DIR / "car_manager.sqlite3"))
SESSION_COOKIE = "car_manager_session"
SESSION_SECONDS = 60 * 60 * 12
LOGIN_WINDOW_SECONDS = 10 * 60
LOGIN_MAX_ATTEMPTS = 5
LOGIN_ATTEMPTS: dict[str, list[float]] = defaultdict(list)
DEFAULT_PASSWORD_STATUS: dict[str, bool] = {}
MAX_UPLOAD_BYTES = 8 * 1024 * 1024
ALLOWED_UPLOADS = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
}

ROLE_PERMISSIONS = {
    "admin": {"read", "write", "delete", "export", "settings", "users"},
    "operator": {"read", "write"},
    "viewer": {"read"},
}
ROLE_MODULES = {
    "admin": {"dashboard", "cars", "inventory", "costs", "sales", "stats", "agent", "system"},
    "operator": {"workbench", "cars", "inventory", "agent"},
    "viewer": {"cars", "inventory", "agent"},
}
ROLE_LABELS = {"admin": "老板", "operator": "销售员", "viewer": "只读访客"}
ROLE_DEFAULT_VIEWS = {"admin": "dashboard", "operator": "workbench", "viewer": "inventory"}
UNSCOPED_AUTHENTICATED_ROUTES = {"/api/meta", "/api/account/password"}
DEFAULT_SETTINGS = {
    "inventory_warning_days": "60",
    "inventory_critical_days": "90",
    "daily_capital_rate": "0.0002",
    "target_profit_rate": "0.10",
    "minimum_profit_rate": "0.07",
    "max_purchase_budget": "0",
}


class ConflictError(Exception):
    pass


SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'admin',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS car_info (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    car_code TEXT NOT NULL UNIQUE,
    brand TEXT NOT NULL,
    model TEXT NOT NULL,
    year_version TEXT,
    license_year INTEGER,
    mileage INTEGER,
    color TEXT,
    energy_type TEXT,
    displacement TEXT,
    configuration TEXT,
    condition_level TEXT,
    vehicle_model_code TEXT,
    first_registration_month TEXT,
    city TEXT,
    transfer_count INTEGER NOT NULL DEFAULT 0,
    usage_type TEXT,
    accident_level TEXT,
    paint_panels INTEGER NOT NULL DEFAULT 0,
    replaced_panels INTEGER NOT NULL DEFAULT 0,
    structural_damage INTEGER NOT NULL DEFAULT 0,
    maintenance_score REAL,
    inspection_json TEXT,
    purchase_date TEXT NOT NULL,
    purchase_price_cents INTEGER NOT NULL DEFAULT 0,
    expected_price_cents INTEGER NOT NULL DEFAULT 0,
    current_price_cents INTEGER NOT NULL DEFAULT 0,
    source_channel TEXT,
    status TEXT NOT NULL DEFAULT '整备中',
    photo_url TEXT,
    remark TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sale_record (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    car_id INTEGER NOT NULL UNIQUE,
    sale_date TEXT NOT NULL,
    sale_price_cents INTEGER NOT NULL DEFAULT 0,
    customer_name TEXT,
    customer_phone TEXT,
    sale_channel TEXT,
    salesperson TEXT,
    finance_income_cents INTEGER NOT NULL DEFAULT 0,
    transfer_fee_cents INTEGER NOT NULL DEFAULT 0,
    remark TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (car_id) REFERENCES car_info(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS car_cost (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    car_id INTEGER NOT NULL,
    cost_type TEXT NOT NULL,
    cost_amount_cents INTEGER NOT NULL DEFAULT 0,
    cost_date TEXT NOT NULL,
    remark TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (car_id) REFERENCES car_info(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS app_settings (
    setting_key TEXT PRIMARY KEY,
    setting_value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS car_event (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    car_id INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    event_date TEXT NOT NULL,
    operator TEXT NOT NULL,
    remark TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (car_id) REFERENCES car_info(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL,
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id INTEGER,
    detail_json TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_conversation (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    agent_state TEXT NOT NULL DEFAULT 'INTAKE',
    current_vehicle_json TEXT NOT NULL DEFAULT '{}',
    context_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_message (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    message_type TEXT NOT NULL DEFAULT 'text',
    tool_name TEXT,
    structured_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    FOREIGN KEY (conversation_id) REFERENCES agent_conversation(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS valuation_request (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL,
    user_message_id INTEGER,
    vehicle_profile_json TEXT NOT NULL,
    missing_fields_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL,
    algorithm_version TEXT NOT NULL,
    requested_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (conversation_id) REFERENCES agent_conversation(id) ON DELETE CASCADE,
    FOREIGN KEY (user_message_id) REFERENCES agent_message(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS valuation_result (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id INTEGER NOT NULL UNIQUE,
    result_json TEXT NOT NULL,
    suggested_open_price_cents INTEGER NOT NULL,
    target_purchase_price_cents INTEGER NOT NULL,
    absolute_ceiling_price_cents INTEGER NOT NULL,
    retail_p25_cents INTEGER NOT NULL,
    retail_p50_cents INTEGER NOT NULL,
    retail_p75_cents INTEGER NOT NULL,
    expected_profit_cents INTEGER NOT NULL,
    expected_inventory_days REAL NOT NULL,
    confidence_level TEXT NOT NULL,
    effective_sample_size REAL NOT NULL,
    engine_version TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (request_id) REFERENCES valuation_request(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS valuation_comparable (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    result_id INTEGER NOT NULL,
    car_id INTEGER,
    source_type TEXT NOT NULL,
    similarity_score REAL NOT NULL,
    final_weight REAL NOT NULL,
    adjusted_price_cents INTEGER NOT NULL,
    snapshot_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (result_id) REFERENCES valuation_result(id) ON DELETE CASCADE,
    FOREIGN KEY (car_id) REFERENCES car_info(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS purchase_draft (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    result_id INTEGER NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'pending',
    vehicle_profile_json TEXT NOT NULL,
    target_purchase_price_cents INTEGER NOT NULL,
    ceiling_price_cents INTEGER NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (result_id) REFERENCES valuation_result(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS valuation_feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    result_id INTEGER NOT NULL UNIQUE,
    decision TEXT NOT NULL,
    actual_purchase_price_cents INTEGER NOT NULL DEFAULT 0,
    actual_sale_price_cents INTEGER NOT NULL DEFAULT 0,
    actual_reconditioning_cost_cents INTEGER NOT NULL DEFAULT 0,
    actual_inventory_days INTEGER NOT NULL DEFAULT 0,
    feedback_note TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (result_id) REFERENCES valuation_result(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS market_listing (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_name TEXT NOT NULL,
    external_id TEXT NOT NULL,
    source_type TEXT NOT NULL,
    brand TEXT NOT NULL,
    model TEXT NOT NULL,
    trim TEXT,
    registration_date TEXT,
    license_year INTEGER,
    mileage_km INTEGER,
    city TEXT,
    price_cents INTEGER NOT NULL,
    published_date TEXT,
    observed_at TEXT NOT NULL,
    days_to_sell INTEGER,
    source_url TEXT NOT NULL,
    source_license TEXT,
    is_anonymized INTEGER NOT NULL DEFAULT 0,
    raw_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(source_name, external_id)
);

CREATE INDEX IF NOT EXISTS idx_car_info_status ON car_info(status);
CREATE INDEX IF NOT EXISTS idx_car_info_brand_model ON car_info(brand, model);
CREATE INDEX IF NOT EXISTS idx_car_info_purchase_date ON car_info(purchase_date);
CREATE INDEX IF NOT EXISTS idx_sale_record_sale_date ON sale_record(sale_date);
CREATE INDEX IF NOT EXISTS idx_car_cost_car_id ON car_cost(car_id);
CREATE INDEX IF NOT EXISTS idx_car_event_car_id ON car_event(car_id, created_at);
CREATE INDEX IF NOT EXISTS idx_audit_log_created_at ON audit_log(created_at);
CREATE INDEX IF NOT EXISTS idx_audit_log_entity ON audit_log(entity_type, entity_id);
CREATE INDEX IF NOT EXISTS idx_agent_conversation_user ON agent_conversation(username, updated_at);
CREATE INDEX IF NOT EXISTS idx_agent_message_conversation ON agent_message(conversation_id, id);
CREATE INDEX IF NOT EXISTS idx_valuation_request_conversation ON valuation_request(conversation_id, created_at);
CREATE INDEX IF NOT EXISTS idx_valuation_comparable_result ON valuation_comparable(result_id);
CREATE INDEX IF NOT EXISTS idx_market_listing_brand_model ON market_listing(brand, model);
CREATE INDEX IF NOT EXISTS idx_market_listing_observed_at ON market_listing(observed_at);

CREATE VIEW IF NOT EXISTS car_cost_totals AS
SELECT car_id, COALESCE(SUM(cost_amount_cents), 0) AS total_cost_cents
FROM car_cost
GROUP BY car_id;
"""

CAR_INFO_AGENT_COLUMNS = {
    "vehicle_model_code": "TEXT",
    "first_registration_month": "TEXT",
    "city": "TEXT",
    "transfer_count": "INTEGER NOT NULL DEFAULT 0",
    "usage_type": "TEXT",
    "accident_level": "TEXT",
    "paint_panels": "INTEGER NOT NULL DEFAULT 0",
    "replaced_panels": "INTEGER NOT NULL DEFAULT 0",
    "structural_damage": "INTEGER NOT NULL DEFAULT 0",
    "maintenance_score": "REAL",
    "inspection_json": "TEXT",
}


class ManagedConnection(sqlite3.Connection):
    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


def connect_db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    repair_empty_sqlite_file()
    conn = sqlite3.connect(DB_PATH, factory=ManagedConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA foreign_keys = ON")
    # Some managed Windows workspaces reject SQLite's default disk journal locks.
    # MEMORY keeps the zero-dependency local app usable; override in production if needed.
    journal_mode = os.environ.get("CAR_MANAGER_SQLITE_JOURNAL", "MEMORY")
    conn.execute(f"PRAGMA journal_mode = {journal_mode}")
    return conn


def repair_empty_sqlite_file() -> None:
    journal = DB_PATH.with_name(DB_PATH.name + "-journal")
    if DB_PATH.exists() and DB_PATH.stat().st_size == 0 and journal.exists():
        journal.unlink()
        DB_PATH.unlink()


def pbkdf2_sha256(password: bytes, salt: bytes, iterations: int) -> bytes:
    backend = getattr(hashlib, "pbkdf2_hmac", None)
    if backend is not None:
        return backend("sha256", password, salt, iterations)
    # PBKDF2 with the default SHA-256 output length uses exactly one 32-byte block.
    current = hmac.new(password, salt + b"\x00\x00\x00\x01", hashlib.sha256).digest()
    derived = bytearray(current)
    for _ in range(1, iterations):
        current = hmac.new(password, current, hashlib.sha256).digest()
        for index, value in enumerate(current):
            derived[index] ^= value
    return bytes(derived)


def hash_password(password: str, salt: str | None = None, iterations: int = 180_000) -> str:
    salt = salt or secrets.token_hex(16)
    digest = pbkdf2_sha256(password.encode("utf-8"), salt.encode("ascii"), iterations)
    encoded = base64.b64encode(digest).decode("ascii")
    return f"pbkdf2_sha256${iterations}${salt}${encoded}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, iterations, salt, expected = stored.split("$", 3)
    except ValueError:
        return False
    if algorithm != "pbkdf2_sha256":
        return False
    candidate = hash_password(password, salt=salt, iterations=int(iterations)).split("$", 3)[3]
    return hmac.compare_digest(candidate, expected)


def load_secret() -> bytes:
    env_secret = os.environ.get("SECRET_KEY")
    if env_secret:
        return env_secret.encode("utf-8")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    secret_path = DATA_DIR / "secret.key"
    if secret_path.exists():
        return secret_path.read_bytes().strip()
    secret = secrets.token_hex(32).encode("ascii")
    secret_path.write_bytes(secret)
    return secret


SECRET = load_secret()


def init_db() -> None:
    with connect_db() as conn:
        conn.executescript(SCHEMA)
        existing_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(car_info)").fetchall()
        }
        for column, declaration in CAR_INFO_AGENT_COLUMNS.items():
            if column not in existing_columns:
                conn.execute(f"ALTER TABLE car_info ADD COLUMN {column} {declaration}")
        for key, value in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO app_settings (setting_key, setting_value, updated_at) VALUES (?, ?, ?)",
                (key, value, now_iso()),
            )
        count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        if count == 0:
            username = os.environ.get("ADMIN_USERNAME", "admin")
            password = os.environ.get("ADMIN_PASSWORD", "admin123456")
            password_hash = hash_password(password)
            conn.execute(
                "INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
                (username, password_hash, "admin", now_iso()),
            )
            DEFAULT_PASSWORD_STATUS[password_hash] = password == "admin123456"


def sign_session(username: str) -> str:
    expires = int(datetime.now().timestamp()) + SESSION_SECONDS
    payload = f"{username}:{expires}"
    signature = hmac.new(SECRET, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}:{signature}"


def verify_session(token: str | None) -> str | None:
    if not token:
        return None
    try:
        username, expires, signature = token.rsplit(":", 2)
    except ValueError:
        return None
    payload = f"{username}:{expires}"
    expected = hmac.new(SECRET, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return None
    if int(expires) < int(datetime.now().timestamp()):
        return None
    return username


def get_user(conn: sqlite3.Connection, username: str) -> dict:
    row = conn.execute("SELECT id, username, role, created_at, password_hash FROM users WHERE username=?", (username,)).fetchone()
    if row is None:
        raise KeyError("用户不存在")
    data = row_to_dict(row)
    data["role_label"] = ROLE_LABELS.get(data["role"], data["role"])
    password_hash = data["password_hash"]
    if password_hash not in DEFAULT_PASSWORD_STATUS:
        DEFAULT_PASSWORD_STATUS[password_hash] = verify_password("admin123456", password_hash)
    data["needs_password_change"] = DEFAULT_PASSWORD_STATUS[password_hash]
    data.pop("password_hash", None)
    return data


def require_permission(user: dict, permission: str) -> None:
    permissions = ROLE_PERMISSIONS.get(user.get("role"), set())
    if permission not in permissions:
        raise PermissionError("当前账号没有执行该操作的权限")


def has_module(user: dict, module: str) -> bool:
    return module in ROLE_MODULES.get(user.get("role"), set())


def require_module(user: dict, module: str) -> None:
    if not has_module(user, module):
        raise PermissionError("当前账号没有访问该功能模块的权限")


def user_access_payload(user: dict) -> dict:
    role = user.get("role")
    return {
        **user,
        "permissions": sorted(ROLE_PERMISSIONS.get(role, set())),
        "modules": sorted(ROLE_MODULES.get(role, set())),
        "default_view": ROLE_DEFAULT_VIEWS.get(role, "inventory"),
    }


def request_module(path: str) -> str | None:
    """Map protected business routes to their owning UI module."""
    if re.fullmatch(r"/api/cars/\d+/costs", path):
        return "costs"
    if path.startswith("/api/uploads") or path.startswith("/api/cars"):
        return "cars"
    if path.startswith("/api/dashboard"):
        return "dashboard"
    if path.startswith("/api/inventory"):
        return "inventory"
    if path.startswith("/api/costs"):
        return "costs"
    if path.startswith("/api/sales"):
        return "sales"
    if path == "/api/predictions/candidate":
        return "agent"
    if path.startswith("/api/stats") or path.startswith("/api/predictions"):
        return "stats"
    if path.startswith("/api/agent") or path.startswith("/api/market"):
        return "agent"
    if path.startswith("/api/settings") or path.startswith("/api/users") or path.startswith("/api/audit"):
        return "system"
    if path == "/api/export/backup":
        return "system"
    export_match = re.fullmatch(r"/api/export/(cars|sales|costs)", path)
    if export_match:
        return {"cars": "cars", "sales": "sales", "costs": "costs"}[export_match.group(1)]
    return None


def validate_password_strength(password: str) -> None:
    if len(password) < 10:
        raise ValueError("新密码至少需要 10 个字符")
    if password.lower() in {"admin123456", "password123", "1234567890"}:
        raise ValueError("新密码过于常见，请更换")
    if not any(char.isalpha() for char in password) or not any(char.isdigit() for char in password):
        raise ValueError("新密码至少应同时包含字母和数字")


def login_is_allowed(client_ip: str) -> bool:
    now = datetime.now().timestamp()
    attempts = [stamp for stamp in LOGIN_ATTEMPTS[client_ip] if now - stamp < LOGIN_WINDOW_SECONDS]
    LOGIN_ATTEMPTS[client_ip] = attempts
    return len(attempts) < LOGIN_MAX_ATTEMPTS


def record_login_failure(client_ip: str) -> None:
    LOGIN_ATTEMPTS[client_ip].append(datetime.now().timestamp())


def clear_login_failures(client_ip: str) -> None:
    LOGIN_ATTEMPTS.pop(client_ip, None)


def get_settings(conn: sqlite3.Connection) -> dict:
    settings = dict(DEFAULT_SETTINGS)
    rows = conn.execute("SELECT setting_key, setting_value FROM app_settings").fetchall()
    settings.update({row["setting_key"]: row["setting_value"] for row in rows})
    return {
        "inventory_warning_days": int(settings["inventory_warning_days"]),
        "inventory_critical_days": int(settings["inventory_critical_days"]),
        "daily_capital_rate": float(settings["daily_capital_rate"]),
        "target_profit_rate": float(settings["target_profit_rate"]),
        "minimum_profit_rate": float(settings["minimum_profit_rate"]),
        "max_purchase_budget": float(settings["max_purchase_budget"]),
    }


def update_settings(conn: sqlite3.Connection, payload: dict) -> dict:
    warning = int(payload.get("inventory_warning_days") or 60)
    critical = int(payload.get("inventory_critical_days") or 90)
    daily_rate = float(payload.get("daily_capital_rate") or 0)
    target_profit_rate = float(payload.get("target_profit_rate") or 0.10)
    minimum_profit_rate = float(payload.get("minimum_profit_rate") or 0.07)
    max_purchase_budget = float(payload.get("max_purchase_budget") or 0)
    inventory_risk_level(0, warning, critical)
    if not 0 <= daily_rate <= 0.01:
        raise ValueError("日资金成本率应位于 0 到 0.01 之间")
    if not 0.01 <= minimum_profit_rate <= target_profit_rate <= 0.30:
        raise ValueError("利润率参数应满足 1% ≤ 最低利润率 ≤ 目标利润率 ≤ 30%")
    if max_purchase_budget < 0:
        raise ValueError("单车收购资金上限不能为负数")
    values = {
        "inventory_warning_days": str(warning),
        "inventory_critical_days": str(critical),
        "daily_capital_rate": str(daily_rate),
        "target_profit_rate": str(target_profit_rate),
        "minimum_profit_rate": str(minimum_profit_rate),
        "max_purchase_budget": str(max_purchase_budget),
    }
    for key, value in values.items():
        conn.execute(
            """
            INSERT INTO app_settings (setting_key, setting_value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(setting_key) DO UPDATE SET setting_value=excluded.setting_value, updated_at=excluded.updated_at
            """,
            (key, value, now_iso()),
        )
    return get_settings(conn)


def log_audit(
    conn: sqlite3.Connection,
    username: str,
    action: str,
    entity_type: str,
    entity_id: int | None = None,
    details: dict | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO audit_log (username, action, entity_type, entity_id, detail_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            username,
            action,
            entity_type,
            entity_id,
            json.dumps(details or {}, ensure_ascii=False, separators=(",", ":")),
            now_iso(),
        ),
    )


def add_car_event(
    conn: sqlite3.Connection,
    car_id: int,
    event_type: str,
    operator: str,
    old_value: object = "",
    new_value: object = "",
    remark: str = "",
    event_date: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO car_event (car_id, event_type, old_value, new_value, event_date, operator, remark, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            car_id,
            event_type,
            clean_text(old_value),
            clean_text(new_value),
            event_date or today_iso(),
            operator,
            clean_text(remark),
            now_iso(),
        ),
    )


def row_to_dict(row: sqlite3.Row | None) -> dict:
    return dict(row) if row is not None else {}


def generate_car_code(conn: sqlite3.Connection) -> str:
    prefix = datetime.now().strftime("CAR%Y%m%d")
    existing = conn.execute("SELECT car_code FROM car_info WHERE car_code LIKE ? ORDER BY car_code DESC", (f"{prefix}%",)).fetchall()
    used = {row["car_code"] for row in existing}
    number = len(used) + 1
    while True:
        code = f"{prefix}{number:03d}"
        if code not in used:
            return code
        number += 1


def parse_int(value: object) -> int | None:
    if value is None or value == "":
        return None
    return int(value)


def parse_bool(value: object) -> int:
    if isinstance(value, bool):
        return int(value)
    return int(clean_text(value).lower() in {"1", "true", "yes", "on", "是", "有"})


def validate_file_url(value: object) -> str:
    url = clean_text(value)
    if not url:
        return ""
    parsed = urlparse(url)
    if url.startswith("/api/uploads/"):
        return url
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return url
    raise ValueError("照片/合同地址必须是 HTTP(S) URL 或系统上传地址")


def upload_signature_matches(extension: str, payload: bytes) -> bool:
    if extension in {".jpg", ".jpeg"}:
        return payload.startswith(b"\xff\xd8\xff")
    if extension == ".png":
        return payload.startswith(b"\x89PNG\r\n\x1a\n")
    if extension == ".webp":
        return len(payload) >= 12 and payload.startswith(b"RIFF") and payload[8:12] == b"WEBP"
    if extension == ".pdf":
        return payload.startswith(b"%PDF-")
    return False


def car_query(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT
            c.*,
            COALESCE(ct.total_cost_cents, 0) AS total_cost_cents,
            s.id AS sale_id,
            s.sale_date,
            s.sale_price_cents,
            s.finance_income_cents,
            s.transfer_fee_cents
        FROM car_info c
        LEFT JOIN car_cost_totals ct ON ct.car_id = c.id
        LEFT JOIN sale_record s ON s.car_id = c.id
        ORDER BY c.created_at DESC, c.id DESC
        """
    ).fetchall()


def serialize_car(
    row: sqlite3.Row,
    as_of: date | None = None,
    warning_days: int = 60,
    critical_days: int = 90,
) -> dict:
    data = row_to_dict(row)
    sale_price = data.get("sale_price_cents") or 0
    finance_income = data.get("finance_income_cents") or 0
    transfer_fee = data.get("transfer_fee_cents") or 0
    purchase_price = data.get("purchase_price_cents") or 0
    total_cost = data.get("total_cost_cents") or 0
    profit = None
    rate = None
    if data.get("sale_id"):
        profit = net_profit_cents(sale_price, finance_income, purchase_price, total_cost, transfer_fee)
        rate = profit_rate(profit, purchase_price)
    inv_days = inventory_days(data.get("purchase_date"), data.get("sale_date"), as_of=as_of)
    risk_level = inventory_risk_level(inv_days, warning_days, critical_days) if data.get("status") in RISK_STOCK_STATUSES else "normal"
    price_basis = sale_price if data.get("sale_id") else (data.get("current_price_cents") or data.get("expected_price_cents") or purchase_price)
    for key in ("purchase_price_cents", "expected_price_cents", "current_price_cents", "total_cost_cents", "sale_price_cents", "finance_income_cents", "transfer_fee_cents"):
        data.pop(key, None)
    data.update(
        {
            "purchase_price": cents_to_yuan(purchase_price),
            "expected_price": cents_to_yuan(row["expected_price_cents"]),
            "current_price": cents_to_yuan(row["current_price_cents"]),
            "total_cost": cents_to_yuan(total_cost),
            "sale_price": cents_to_yuan(sale_price) if data.get("sale_id") else None,
            "finance_income": cents_to_yuan(finance_income) if data.get("sale_id") else None,
            "transfer_fee": cents_to_yuan(transfer_fee) if data.get("sale_id") else None,
            "net_profit": cents_to_yuan(profit) if profit is not None else None,
            "profit_rate": rate,
            "inventory_days": inv_days,
            "price_segment": price_segment_from_cents(price_basis),
            "risk_level": risk_level,
            "is_overdue_60": data.get("status") in RISK_STOCK_STATUSES and inv_days >= warning_days,
            "is_overdue_90": data.get("status") in RISK_STOCK_STATUSES and inv_days >= critical_days,
        }
    )
    return data


def serialized_cars(conn: sqlite3.Connection, as_of: date | None = None) -> list[dict]:
    settings = get_settings(conn)
    return [
        serialize_car(
            row,
            as_of=as_of,
            warning_days=settings["inventory_warning_days"],
            critical_days=settings["inventory_critical_days"],
        )
        for row in car_query(conn)
    ]


def project_car_for_user(car: dict, user: dict) -> dict:
    if user.get("role") == "admin":
        return car
    projected = dict(car)
    for field in (
        "total_cost",
        "sale_id",
        "sale_date",
        "sale_price",
        "finance_income",
        "transfer_fee",
        "net_profit",
        "profit_rate",
        "customer_name",
        "customer_phone",
        "sale_channel",
        "salesperson",
    ):
        projected.pop(field, None)
    return projected


def project_inventory_summary_for_user(summary: dict, user: dict) -> dict:
    if user.get("role") == "admin":
        return summary
    return {
        "inventory_count": summary["inventory_count"],
        "warning_count": summary["warning_count"],
        "critical_count": summary["critical_count"],
    }


def sale_rows(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT
            s.*,
            c.car_code,
            c.brand,
            c.model,
            c.year_version,
            c.purchase_date,
            c.purchase_price_cents,
            COALESCE(ct.total_cost_cents, 0) AS total_cost_cents
        FROM sale_record s
        JOIN car_info c ON c.id = s.car_id
        LEFT JOIN car_cost_totals ct ON ct.car_id = c.id
        ORDER BY s.sale_date DESC, s.id DESC
        """
    ).fetchall()


def serialize_sale(row: sqlite3.Row) -> dict:
    data = row_to_dict(row)
    profit = net_profit_cents(
        data["sale_price_cents"],
        data["finance_income_cents"],
        data["purchase_price_cents"],
        data["total_cost_cents"],
        data["transfer_fee_cents"],
    )
    inv_days = inventory_days(data["purchase_date"], data["sale_date"])
    for key in ("sale_price_cents", "finance_income_cents", "transfer_fee_cents", "purchase_price_cents", "total_cost_cents"):
        data.pop(key, None)
    data.update(
        {
            "sale_price": cents_to_yuan(row["sale_price_cents"]),
            "finance_income": cents_to_yuan(row["finance_income_cents"]),
            "transfer_fee": cents_to_yuan(row["transfer_fee_cents"]),
            "purchase_price": cents_to_yuan(row["purchase_price_cents"]),
            "total_cost": cents_to_yuan(row["total_cost_cents"]),
            "net_profit": cents_to_yuan(profit),
            "profit_rate": profit_rate(profit, row["purchase_price_cents"]),
            "inventory_days": inv_days,
            "price_segment": price_segment_from_cents(row["sale_price_cents"]),
        }
    )
    return data


def filter_sales(sales: list[dict], query: dict[str, list[str]]) -> list[dict]:
    month = clean_text(first(query, "month"))
    brand = clean_text(first(query, "brand")).lower()
    model = clean_text(first(query, "model")).lower()
    channel = clean_text(first(query, "channel")).lower()
    salesperson = clean_text(first(query, "salesperson")).lower()
    min_profit = yuan_to_cents(first(query, "min_profit")) if first(query, "min_profit") not in (None, "") else None
    max_profit = yuan_to_cents(first(query, "max_profit")) if first(query, "max_profit") not in (None, "") else None
    result = []
    for sale in sales:
        if month and not sale["sale_date"].startswith(month):
            continue
        if brand and brand not in clean_text(sale.get("brand")).lower():
            continue
        if model and model not in clean_text(sale.get("model")).lower():
            continue
        if channel and channel not in clean_text(sale.get("sale_channel")).lower():
            continue
        if salesperson and salesperson not in clean_text(sale.get("salesperson")).lower():
            continue
        profit_cents = yuan_to_cents(sale["net_profit"])
        if min_profit is not None and profit_cents < min_profit:
            continue
        if max_profit is not None and profit_cents > max_profit:
            continue
        result.append(sale)
    return result


def serialize_cost(row: sqlite3.Row) -> dict:
    data = row_to_dict(row)
    cents = data.pop("cost_amount_cents")
    data["cost_amount"] = cents_to_yuan(cents)
    return data


def filter_cars(cars: list[dict], query: dict[str, list[str]]) -> list[dict]:
    brand = clean_text(first(query, "brand")).lower()
    model = clean_text(first(query, "model")).lower()
    status = clean_text(first(query, "status"))
    segment = clean_text(first(query, "price_segment"))
    overdue = clean_text(first(query, "overdue"))
    overdue_days = int(first(query, "overdue_days") or 60)
    result = []
    for car in cars:
        if brand and brand not in clean_text(car.get("brand")).lower():
            continue
        if model and model not in clean_text(car.get("model")).lower():
            continue
        if status and car.get("status") != status:
            continue
        if segment and car.get("price_segment") != segment:
            continue
        if overdue == "1" and not (car.get("status") in RISK_STOCK_STATUSES and car.get("inventory_days", 0) >= overdue_days):
            continue
        result.append(car)
    return result


def first(query: dict[str, list[str]], key: str, default: str | None = None) -> str | None:
    values = query.get(key)
    if not values:
        return default
    return values[0]


def create_car(conn: sqlite3.Connection, payload: dict, operator: str = "system") -> dict:
    brand = clean_text(payload.get("brand"))
    model = clean_text(payload.get("model"))
    purchase_date = clean_text(payload.get("purchase_date"), today_iso())
    if not brand or not model:
        raise ValueError("品牌和车型不能为空")
    parse_date(purchase_date)
    status = validate_status(payload.get("status") or "整备中")
    if status == "已售出":
        raise ValueError("车辆必须通过销售登记进入已售出状态")
    car_code = clean_text(payload.get("car_code")) or generate_car_code(conn)
    purchase_price = yuan_to_cents(payload.get("purchase_price"))
    expected_price = yuan_to_cents(payload.get("expected_price"))
    current_price = yuan_to_cents(payload.get("current_price")) if payload.get("current_price") not in (None, "") else expected_price
    if purchase_price <= 0:
        raise ValueError("购入价格必须大于 0")
    if expected_price < 0 or current_price < 0:
        raise ValueError("预计售价和当前售价不能为负数")
    mileage = parse_int(payload.get("mileage"))
    if mileage is not None and mileage < 0:
        raise ValueError("里程数不能为负数")
    first_registration_month = clean_text(payload.get("first_registration_month"))
    if first_registration_month and not re.fullmatch(r"(?:19|20)\d{2}-(?:0[1-9]|1[0-2])", first_registration_month):
        raise ValueError("首次上牌月份格式应为 YYYY-MM")
    transfer_count = parse_int(payload.get("transfer_count")) or 0
    paint_panels = parse_int(payload.get("paint_panels")) or 0
    replaced_panels = parse_int(payload.get("replaced_panels")) or 0
    if min(transfer_count, paint_panels, replaced_panels) < 0:
        raise ValueError("过户次数、做漆面数和更换覆盖件数不能为负数")
    maintenance_score = (
        float(payload.get("maintenance_score"))
        if payload.get("maintenance_score") not in (None, "")
        else None
    )
    if maintenance_score is not None and not 0 <= maintenance_score <= 1:
        raise ValueError("维保完整度应位于 0 到 1 之间")
    now = now_iso()
    cursor = conn.execute(
        """
        INSERT INTO car_info (
            car_code, brand, model, year_version, license_year, mileage, color, energy_type,
            displacement, configuration, condition_level, vehicle_model_code,
            first_registration_month, city, transfer_count, usage_type, accident_level,
            paint_panels, replaced_panels, structural_damage, maintenance_score, inspection_json,
            purchase_date, purchase_price_cents, expected_price_cents, current_price_cents,
            source_channel, status, photo_url, remark, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            car_code,
            brand,
            model,
            clean_text(payload.get("year_version")),
            parse_int(payload.get("license_year")),
            mileage,
            clean_text(payload.get("color")),
            clean_text(payload.get("energy_type")),
            clean_text(payload.get("displacement")),
            clean_text(payload.get("configuration")),
            clean_text(payload.get("condition_level")),
            clean_text(payload.get("vehicle_model_code")),
            first_registration_month,
            clean_text(payload.get("city")),
            transfer_count,
            clean_text(payload.get("usage_type")),
            clean_text(payload.get("accident_level")),
            paint_panels,
            replaced_panels,
            parse_bool(payload.get("structural_damage")),
            maintenance_score,
            clean_text(payload.get("inspection_json")),
            purchase_date,
            purchase_price,
            expected_price,
            current_price,
            clean_text(payload.get("source_channel")),
            status,
            validate_file_url(payload.get("photo_url")),
            clean_text(payload.get("remark")),
            now,
            now,
        ),
    )
    add_car_event(conn, cursor.lastrowid, "车辆建档", operator, "", status, clean_text(payload.get("remark")), purchase_date)
    if current_price:
        add_car_event(conn, cursor.lastrowid, "初始定价", operator, "", cents_to_yuan(current_price), "", purchase_date)
    log_audit(conn, operator, "创建", "车辆", cursor.lastrowid, {"car_code": car_code, "brand": brand, "model": model})
    return get_car(conn, cursor.lastrowid)


def update_car(conn: sqlite3.Connection, car_id: int, payload: dict, operator: str = "system") -> dict:
    old = conn.execute(
        "SELECT c.*, EXISTS(SELECT 1 FROM sale_record s WHERE s.car_id=c.id) AS has_sale FROM car_info c WHERE c.id=?",
        (car_id,),
    ).fetchone()
    if old is None:
        raise KeyError("车辆不存在")
    purchase_price = yuan_to_cents(payload.get("purchase_price"))
    expected_price = yuan_to_cents(payload.get("expected_price"))
    current_price = yuan_to_cents(payload.get("current_price"))
    status = validate_status(payload.get("status"))
    purchase_date = clean_text(payload.get("purchase_date"))
    parse_date(purchase_date)
    if purchase_price <= 0:
        raise ValueError("购入价格必须大于 0")
    if expected_price < 0 or current_price < 0:
        raise ValueError("售价不能为负数")
    if status == "已售出" and not old["has_sale"]:
        raise ValueError("车辆必须通过销售登记进入已售出状态")
    if old["has_sale"] and status != "已售出":
        raise ValueError("已有关联销售记录，不能直接改为非已售状态；应先删除销售记录")
    mileage = parse_int(payload.get("mileage"))
    if mileage is not None and mileage < 0:
        raise ValueError("里程数不能为负数")
    first_registration_month = clean_text(payload.get("first_registration_month"))
    if first_registration_month and not re.fullmatch(r"(?:19|20)\d{2}-(?:0[1-9]|1[0-2])", first_registration_month):
        raise ValueError("首次上牌月份格式应为 YYYY-MM")
    transfer_count = parse_int(payload.get("transfer_count")) or 0
    paint_panels = parse_int(payload.get("paint_panels")) or 0
    replaced_panels = parse_int(payload.get("replaced_panels")) or 0
    if min(transfer_count, paint_panels, replaced_panels) < 0:
        raise ValueError("过户次数、做漆面数和更换覆盖件数不能为负数")
    maintenance_score = (
        float(payload.get("maintenance_score"))
        if payload.get("maintenance_score") not in (None, "")
        else None
    )
    if maintenance_score is not None and not 0 <= maintenance_score <= 1:
        raise ValueError("维保完整度应位于 0 到 1 之间")
    fields = {
        "car_code": clean_text(payload.get("car_code")),
        "brand": clean_text(payload.get("brand")),
        "model": clean_text(payload.get("model")),
        "year_version": clean_text(payload.get("year_version")),
        "license_year": parse_int(payload.get("license_year")),
        "mileage": mileage,
        "color": clean_text(payload.get("color")),
        "energy_type": clean_text(payload.get("energy_type")),
        "displacement": clean_text(payload.get("displacement")),
        "configuration": clean_text(payload.get("configuration")),
        "condition_level": clean_text(payload.get("condition_level")),
        "vehicle_model_code": clean_text(payload.get("vehicle_model_code")),
        "first_registration_month": first_registration_month,
        "city": clean_text(payload.get("city")),
        "transfer_count": transfer_count,
        "usage_type": clean_text(payload.get("usage_type")),
        "accident_level": clean_text(payload.get("accident_level")),
        "paint_panels": paint_panels,
        "replaced_panels": replaced_panels,
        "structural_damage": parse_bool(payload.get("structural_damage")),
        "maintenance_score": maintenance_score,
        "inspection_json": clean_text(payload.get("inspection_json")),
        "purchase_date": purchase_date,
        "purchase_price_cents": purchase_price,
        "expected_price_cents": expected_price,
        "current_price_cents": current_price,
        "source_channel": clean_text(payload.get("source_channel")),
        "status": status,
        "photo_url": validate_file_url(payload.get("photo_url")),
        "remark": clean_text(payload.get("remark")),
        "updated_at": now_iso(),
    }
    if not fields["brand"] or not fields["model"] or not fields["purchase_date"]:
        raise ValueError("品牌、车型和购入日期不能为空")
    assignments = ", ".join(f"{key}=?" for key in fields)
    cursor = conn.execute(f"UPDATE car_info SET {assignments} WHERE id=?", (*fields.values(), car_id))
    if cursor.rowcount == 0:
        raise KeyError("车辆不存在")
    if old["status"] != status:
        add_car_event(conn, car_id, "状态变更", operator, old["status"], status, clean_text(payload.get("remark")))
    if old["current_price_cents"] != current_price:
        add_car_event(
            conn,
            car_id,
            "调价",
            operator,
            cents_to_yuan(old["current_price_cents"]),
            cents_to_yuan(current_price),
            clean_text(payload.get("remark")),
        )
    log_audit(conn, operator, "更新", "车辆", car_id, {"car_code": fields["car_code"]})
    return get_car(conn, car_id)


def get_car(conn: sqlite3.Connection, car_id: int) -> dict:
    row = conn.execute(
        """
        SELECT
            c.*,
            COALESCE(ct.total_cost_cents, 0) AS total_cost_cents,
            s.id AS sale_id,
            s.sale_date,
            s.sale_price_cents,
            s.finance_income_cents,
            s.transfer_fee_cents
        FROM car_info c
        LEFT JOIN car_cost_totals ct ON ct.car_id = c.id
        LEFT JOIN sale_record s ON s.car_id = c.id
        WHERE c.id=?
        """,
        (car_id,),
    ).fetchone()
    if row is None:
        raise KeyError("车辆不存在")
    settings = get_settings(conn)
    return serialize_car(
        row,
        warning_days=settings["inventory_warning_days"],
        critical_days=settings["inventory_critical_days"],
    )


def update_inventory(conn: sqlite3.Connection, car_id: int, payload: dict, operator: str) -> dict:
    old = conn.execute(
        "SELECT c.*, EXISTS(SELECT 1 FROM sale_record s WHERE s.car_id=c.id) AS has_sale FROM car_info c WHERE c.id=?",
        (car_id,),
    ).fetchone()
    if old is None:
        raise KeyError("车辆不存在")
    if old["has_sale"]:
        raise ValueError("已售车辆不能通过库存模块修改；应在销售模块处理")
    status = validate_status(payload.get("status") or old["status"])
    if status == "已售出":
        raise ValueError("车辆必须通过销售登记进入已售出状态")
    current_price = (
        yuan_to_cents(payload.get("current_price"))
        if payload.get("current_price") not in (None, "")
        else old["current_price_cents"]
    )
    if current_price < 0:
        raise ValueError("当前售价不能为负数")
    remark = clean_text(payload.get("remark"))
    conn.execute(
        "UPDATE car_info SET status=?, current_price_cents=?, updated_at=? WHERE id=?",
        (status, current_price, now_iso(), car_id),
    )
    if old["status"] != status:
        add_car_event(conn, car_id, "状态变更", operator, old["status"], status, remark)
    if old["current_price_cents"] != current_price:
        add_car_event(
            conn,
            car_id,
            "调价",
            operator,
            cents_to_yuan(old["current_price_cents"]),
            cents_to_yuan(current_price),
            remark,
        )
    if old["status"] == status and old["current_price_cents"] == current_price and remark:
        add_car_event(conn, car_id, "库存备注", operator, "", "", remark)
    log_audit(
        conn,
        operator,
        "库存调整",
        "车辆",
        car_id,
        {"status": status, "current_price": cents_to_yuan(current_price), "remark": remark},
    )
    return get_car(conn, car_id)


def inventory_summary(conn: sqlite3.Connection) -> dict:
    cars = [car for car in serialized_cars(conn) if car["status"] in UNSOLD_STATUSES]
    active = [car for car in cars if car["status"] in ACTIVE_STOCK_STATUSES]
    purchase_cost = sum(yuan_to_cents(car["purchase_price"]) for car in active)
    listing_value = sum(yuan_to_cents(car["current_price"]) for car in active)
    total_extra_cost = sum(yuan_to_cents(car["total_cost"]) for car in active)
    warning_count = sum(car["risk_level"] == "warning" for car in active)
    critical_count = sum(car["risk_level"] == "critical" for car in active)
    return {
        "inventory_count": len(active),
        "purchase_cost": cents_to_yuan(purchase_cost),
        "listing_value": cents_to_yuan(listing_value),
        "book_margin": cents_to_yuan(listing_value - purchase_cost - total_extra_cost),
        "warning_count": warning_count,
        "critical_count": critical_count,
    }


def car_events(conn: sqlite3.Connection, car_id: int) -> list[dict]:
    rows = conn.execute(
        """
        SELECT id, car_id, event_type, old_value, new_value, event_date, operator, remark, created_at
        FROM car_event
        WHERE car_id=?
        ORDER BY event_date DESC, id DESC
        """,
        (car_id,),
    ).fetchall()
    return [row_to_dict(row) for row in rows]


def create_sale(conn: sqlite3.Connection, payload: dict, operator: str = "system") -> dict:
    car_id = int(payload.get("car_id") or 0)
    if car_id <= 0:
        raise ValueError("请选择车辆")
    car = conn.execute("SELECT id, purchase_date, status FROM car_info WHERE id=?", (car_id,)).fetchone()
    if car is None:
        raise KeyError("车辆不存在")
    if car["status"] in {"已售出", "已退车"}:
        raise ValueError(f"当前车辆状态为“{car['status']}”，不能登记销售")
    sale_date = clean_text(payload.get("sale_date"), today_iso())
    sale_day = parse_date(sale_date)
    purchase_day = parse_date(car["purchase_date"])
    if sale_day and purchase_day and sale_day < purchase_day:
        raise ValueError("销售日期不能早于购入日期")
    sale_price = yuan_to_cents(payload.get("sale_price"))
    finance_income = yuan_to_cents(payload.get("finance_income"))
    transfer_fee = yuan_to_cents(payload.get("transfer_fee"))
    if sale_price <= 0:
        raise ValueError("成交价格必须大于 0")
    if finance_income < 0 or transfer_fee < 0:
        raise ValueError("返佣和过户费用不能为负数")
    now = now_iso()
    cursor = conn.execute(
        """
        INSERT INTO sale_record (
            car_id, sale_date, sale_price_cents, customer_name, customer_phone, sale_channel,
            salesperson, finance_income_cents, transfer_fee_cents, remark, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            car_id,
            sale_date,
            sale_price,
            clean_text(payload.get("customer_name")),
            clean_text(payload.get("customer_phone")),
            clean_text(payload.get("sale_channel")),
            clean_text(payload.get("salesperson")),
            finance_income,
            transfer_fee,
            clean_text(payload.get("remark")),
            now,
            now,
        ),
    )
    conn.execute("UPDATE car_info SET status='已售出', updated_at=? WHERE id=?", (now, car_id))
    add_car_event(conn, car_id, "销售成交", operator, car["status"], "已售出", clean_text(payload.get("remark")), sale_date)
    log_audit(conn, operator, "创建", "销售", cursor.lastrowid, {"car_id": car_id, "sale_date": sale_date})
    return get_sale(conn, cursor.lastrowid)


def update_sale(conn: sqlite3.Connection, sale_id: int, payload: dict, operator: str = "system") -> dict:
    old = conn.execute(
        """
        SELECT s.*, c.purchase_date
        FROM sale_record s
        JOIN car_info c ON c.id=s.car_id
        WHERE s.id=?
        """,
        (sale_id,),
    ).fetchone()
    if old is None:
        raise KeyError("销售记录不存在")
    sale_date = clean_text(payload.get("sale_date"))
    sale_day = parse_date(sale_date)
    purchase_day = parse_date(old["purchase_date"])
    if sale_day and purchase_day and sale_day < purchase_day:
        raise ValueError("销售日期不能早于购入日期")
    sale_price = yuan_to_cents(payload.get("sale_price"))
    finance_income = yuan_to_cents(payload.get("finance_income"))
    transfer_fee = yuan_to_cents(payload.get("transfer_fee"))
    if sale_price <= 0:
        raise ValueError("成交价格必须大于 0")
    if finance_income < 0 or transfer_fee < 0:
        raise ValueError("返佣和过户费用不能为负数")
    fields = {
        "sale_date": sale_date,
        "sale_price_cents": sale_price,
        "customer_name": clean_text(payload.get("customer_name")),
        "customer_phone": clean_text(payload.get("customer_phone")),
        "sale_channel": clean_text(payload.get("sale_channel")),
        "salesperson": clean_text(payload.get("salesperson")),
        "finance_income_cents": finance_income,
        "transfer_fee_cents": transfer_fee,
        "remark": clean_text(payload.get("remark")),
        "updated_at": now_iso(),
    }
    if not fields["sale_date"]:
        raise ValueError("销售日期不能为空")
    assignments = ", ".join(f"{key}=?" for key in fields)
    cursor = conn.execute(f"UPDATE sale_record SET {assignments} WHERE id=?", (*fields.values(), sale_id))
    if cursor.rowcount == 0:
        raise KeyError("销售记录不存在")
    log_audit(conn, operator, "更新", "销售", sale_id, {"sale_date": sale_date})
    return get_sale(conn, sale_id)


def get_sale(conn: sqlite3.Connection, sale_id: int) -> dict:
    row = conn.execute(
        """
        SELECT
            s.*,
            c.car_code,
            c.brand,
            c.model,
            c.year_version,
            c.purchase_date,
            c.purchase_price_cents,
            COALESCE(ct.total_cost_cents, 0) AS total_cost_cents
        FROM sale_record s
        JOIN car_info c ON c.id = s.car_id
        LEFT JOIN car_cost_totals ct ON ct.car_id = c.id
        WHERE s.id=?
        """,
        (sale_id,),
    ).fetchone()
    if row is None:
        raise KeyError("销售记录不存在")
    return serialize_sale(row)


def create_cost(conn: sqlite3.Connection, car_id: int, payload: dict, operator: str = "system") -> dict:
    car = conn.execute("SELECT id FROM car_info WHERE id=?", (car_id,)).fetchone()
    if car is None:
        raise KeyError("车辆不存在")
    amount = yuan_to_cents(payload.get("cost_amount"))
    if amount <= 0:
        raise ValueError("成本金额必须大于 0")
    cost_date = clean_text(payload.get("cost_date"), today_iso())
    parse_date(cost_date)
    now = now_iso()
    cursor = conn.execute(
        """
        INSERT INTO car_cost (car_id, cost_type, cost_amount_cents, cost_date, remark, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            car_id,
            validate_cost_type(payload.get("cost_type") or "其他成本"),
            amount,
            cost_date,
            clean_text(payload.get("remark")),
            now,
            now,
        ),
    )
    log_audit(
        conn,
        operator,
        "创建",
        "成本",
        cursor.lastrowid,
        {"car_id": car_id, "cost_type": validate_cost_type(payload.get("cost_type") or "其他成本")},
    )
    return get_cost(conn, cursor.lastrowid)


def update_cost(conn: sqlite3.Connection, cost_id: int, payload: dict, operator: str = "system") -> dict:
    amount = yuan_to_cents(payload.get("cost_amount"))
    if amount <= 0:
        raise ValueError("成本金额必须大于 0")
    cost_date = clean_text(payload.get("cost_date"), today_iso())
    parse_date(cost_date)
    fields = {
        "cost_type": validate_cost_type(payload.get("cost_type") or "其他成本"),
        "cost_amount_cents": amount,
        "cost_date": cost_date,
        "remark": clean_text(payload.get("remark")),
        "updated_at": now_iso(),
    }
    assignments = ", ".join(f"{key}=?" for key in fields)
    cursor = conn.execute(f"UPDATE car_cost SET {assignments} WHERE id=?", (*fields.values(), cost_id))
    if cursor.rowcount == 0:
        raise KeyError("成本记录不存在")
    log_audit(conn, operator, "更新", "成本", cost_id, {"cost_type": fields["cost_type"]})
    return get_cost(conn, cost_id)


def get_cost(conn: sqlite3.Connection, cost_id: int) -> dict:
    row = conn.execute(
        """
        SELECT cc.*, c.car_code, c.brand, c.model
        FROM car_cost cc
        JOIN car_info c ON c.id = cc.car_id
        WHERE cc.id=?
        """,
        (cost_id,),
    ).fetchone()
    if row is None:
        raise KeyError("成本记录不存在")
    return serialize_cost(row)


def list_costs(conn: sqlite3.Connection, query: dict[str, list[str]]) -> list[dict]:
    rows = conn.execute(
        """
        SELECT cc.*, c.car_code, c.brand, c.model
        FROM car_cost cc
        JOIN car_info c ON c.id = cc.car_id
        ORDER BY cc.cost_date DESC, cc.id DESC
        """
    ).fetchall()
    car_id = int(first(query, "car_id") or 0)
    cost_type = clean_text(first(query, "cost_type"))
    date_from = clean_text(first(query, "date_from"))
    date_to = clean_text(first(query, "date_to"))
    result = []
    for row in rows:
        if car_id and row["car_id"] != car_id:
            continue
        if cost_type and row["cost_type"] != cost_type:
            continue
        if date_from and row["cost_date"] < date_from:
            continue
        if date_to and row["cost_date"] > date_to:
            continue
        result.append(serialize_cost(row))
    return result


def average_inventory_count(conn: sqlite3.Connection, year: int, month: int) -> float:
    rows = conn.execute(
        """
        SELECT c.purchase_date, c.status, s.sale_date
        FROM car_info c
        LEFT JOIN sale_record s ON s.car_id=c.id
        WHERE c.status != '已退车'
        """
    ).fetchall()
    day_count = monthrange(year, month)[1]
    daily_counts = []
    for day_number in range(1, day_count + 1):
        current_day = date(year, month, day_number)
        count = 0
        for row in rows:
            purchase_day = parse_date(row["purchase_date"])
            sale_day = parse_date(row["sale_date"]) if row["sale_date"] else None
            if purchase_day and purchase_day <= current_day and (sale_day is None or sale_day >= current_day):
                count += 1
        daily_counts.append(count)
    return round(sum(daily_counts) / len(daily_counts), 2) if daily_counts else 0.0


def monthly_statistics(conn: sqlite3.Connection, year: int) -> list[dict]:
    months = {
        f"{year}-{month:02d}": {
            "month": f"{year}-{month:02d}",
            "sale_count": 0,
            "purchase_count": 0,
            "total_sale_amount_cents": 0,
            "total_purchase_cost_cents": 0,
            "total_extra_cost_cents": 0,
            "total_profit_cents": 0,
            "inventory_days": [],
        }
        for month in range(1, 13)
    }
    for row in conn.execute("SELECT purchase_date FROM car_info WHERE substr(purchase_date, 1, 4)=?", (str(year),)):
        key = row["purchase_date"][:7]
        if key in months:
            months[key]["purchase_count"] += 1
    for row in sale_rows(conn):
        key = row["sale_date"][:7]
        if key not in months:
            continue
        profit = net_profit_cents(
            row["sale_price_cents"],
            row["finance_income_cents"],
            row["purchase_price_cents"],
            row["total_cost_cents"],
            row["transfer_fee_cents"],
        )
        months[key]["sale_count"] += 1
        months[key]["total_sale_amount_cents"] += row["sale_price_cents"]
        months[key]["total_purchase_cost_cents"] += row["purchase_price_cents"]
        months[key]["total_extra_cost_cents"] += row["total_cost_cents"] + row["transfer_fee_cents"]
        months[key]["total_profit_cents"] += profit
        months[key]["inventory_days"].append(inventory_days(row["purchase_date"], row["sale_date"]))
    result = []
    for month_number, item in enumerate(months.values(), start=1):
        sale_count = item["sale_count"]
        avg_inventory = round(sum(item["inventory_days"]) / len(item["inventory_days"]), 1) if item["inventory_days"] else 0
        avg_inventory_count = average_inventory_count(conn, year, month_number)
        total_profit = item["total_profit_cents"]
        result.append(
            {
                "month": item["month"],
                "sale_count": sale_count,
                "purchase_count": item["purchase_count"],
                "total_sale_amount": cents_to_yuan(item["total_sale_amount_cents"]),
                "total_purchase_cost": cents_to_yuan(item["total_purchase_cost_cents"]),
                "total_extra_cost": cents_to_yuan(item["total_extra_cost_cents"]),
                "total_profit": cents_to_yuan(total_profit),
                "avg_profit": cents_to_yuan(total_profit // sale_count) if sale_count else 0,
                "avg_inventory_days": avg_inventory,
                "avg_inventory_count": avg_inventory_count,
                "inventory_turnover_rate": inventory_turnover_rate(sale_count, avg_inventory_count),
            }
        )
    return result


def group_model_history(conn: sqlite3.Connection, model: str) -> list[dict]:
    needle = clean_text(model).lower()
    groups: dict[str, dict] = {}
    for row in sale_rows(conn):
        if needle and needle not in clean_text(row["model"]).lower():
            continue
        year = row["sale_date"][:4]
        bucket = groups.setdefault(year, {"year": year, "sale_count": 0, "purchase": 0, "sale": 0, "profit": 0, "days": []})
        profit = net_profit_cents(row["sale_price_cents"], row["finance_income_cents"], row["purchase_price_cents"], row["total_cost_cents"], row["transfer_fee_cents"])
        bucket["sale_count"] += 1
        bucket["purchase"] += row["purchase_price_cents"]
        bucket["sale"] += row["sale_price_cents"]
        bucket["profit"] += profit
        bucket["days"].append(inventory_days(row["purchase_date"], row["sale_date"]))
    result = []
    for bucket in sorted(groups.values(), key=lambda item: item["year"]):
        count = bucket["sale_count"]
        result.append(
            {
                "year": bucket["year"],
                "sale_count": count,
                "avg_purchase_price": cents_to_yuan(bucket["purchase"] // count) if count else 0,
                "avg_sale_price": cents_to_yuan(bucket["sale"] // count) if count else 0,
                "avg_profit": cents_to_yuan(bucket["profit"] // count) if count else 0,
                "avg_inventory_days": round(sum(bucket["days"]) / len(bucket["days"]), 1) if bucket["days"] else 0,
            }
        )
    return result


def segment_statistics(conn: sqlite3.Connection) -> list[dict]:
    current_stock = {segment.label: 0 for segment in PRICE_SEGMENTS}
    for car in serialized_cars(conn):
        if car["status"] in ACTIVE_STOCK_STATUSES:
            current_stock[car["price_segment"]] += 1
    buckets = {
        segment.label: {
            "price_segment": segment.label,
            "sale_count": 0,
            "total_profit_cents": 0,
            "days": [],
            "monthly_counts": {},
        }
        for segment in PRICE_SEGMENTS
    }
    for row in sale_rows(conn):
        label = price_segment_from_cents(row["sale_price_cents"])
        bucket = buckets[label]
        profit = net_profit_cents(row["sale_price_cents"], row["finance_income_cents"], row["purchase_price_cents"], row["total_cost_cents"], row["transfer_fee_cents"])
        bucket["sale_count"] += 1
        bucket["total_profit_cents"] += profit
        bucket["days"].append(inventory_days(row["purchase_date"], row["sale_date"]))
        month = row["sale_date"][:7]
        bucket["monthly_counts"][month] = bucket["monthly_counts"].get(month, 0) + 1
    result = []
    for label, bucket in buckets.items():
        monthly_values = [bucket["monthly_counts"][key] for key in sorted(bucket["monthly_counts"])]
        forecast = moving_average(monthly_values, 3)
        safety_stock = 1 if label in {"12-20万", "20万以上"} else 2
        if label == "5-8万":
            safety_stock = 3
        stock = current_stock[label]
        count = bucket["sale_count"]
        suggestion = 0 if count == 0 else restock_quantity(forecast, safety_stock, stock)
        avg_days = round(sum(bucket["days"]) / len(bucket["days"]), 1) if bucket["days"] else 0
        avg_profit = bucket["total_profit_cents"] // count if count else 0
        result.append(
            {
                "price_segment": label,
                "current_stock": stock,
                "sale_count": count,
                "total_profit": cents_to_yuan(bucket["total_profit_cents"]),
                "avg_profit": cents_to_yuan(avg_profit),
                "avg_inventory_days": avg_days,
                "forecast_next_month_sales": forecast,
                "safety_stock": safety_stock,
                "suggested_restock": suggestion,
                "advice": segment_advice(label, avg_days, cents_to_yuan(avg_profit), suggestion, count),
            }
        )
    return result


def segment_advice(label: str, avg_days: float, avg_profit: float, suggestion: int, sale_count: int) -> str:
    if sale_count == 0:
        return "历史样本不足，暂不建议补货"
    if suggestion > 0 and avg_days <= 35:
        return "周转健康，可优先补货"
    if avg_days >= 60:
        return "周转偏慢，谨慎采购并关注降价"
    if avg_profit <= 0:
        return "利润质量不足，复盘采购价"
    if label == "20万以上":
        return "高资金占用，控制库存规模"
    return "保持观察，按实际成交节奏采购"


def brand_statistics(conn: sqlite3.Connection) -> list[dict]:
    buckets: dict[str, dict] = {}
    for row in sale_rows(conn):
        label = row["brand"] or "未填写"
        bucket = buckets.setdefault(label, {"brand": label, "sale_count": 0, "profit": 0, "days": []})
        profit = net_profit_cents(row["sale_price_cents"], row["finance_income_cents"], row["purchase_price_cents"], row["total_cost_cents"], row["transfer_fee_cents"])
        bucket["sale_count"] += 1
        bucket["profit"] += profit
        bucket["days"].append(inventory_days(row["purchase_date"], row["sale_date"]))
    result = []
    for bucket in buckets.values():
        count = bucket["sale_count"]
        result.append(
            {
                "brand": bucket["brand"],
                "sale_count": count,
                "total_profit": cents_to_yuan(bucket["profit"]),
                "avg_profit": cents_to_yuan(bucket["profit"] // count) if count else 0,
                "avg_inventory_days": round(sum(bucket["days"]) / len(bucket["days"]), 1) if bucket["days"] else 0,
            }
        )
    return sorted(result, key=lambda item: item["total_profit"], reverse=True)


def prediction_history(conn: sqlite3.Connection) -> dict:
    rows = sale_rows(conn)
    global_total = len(rows)
    global_success = sum(inventory_days(row["purchase_date"], row["sale_date"]) <= 30 for row in rows)
    prior = global_success / global_total if global_total else 0.5
    groups = {
        "model": defaultdict(lambda: {"total": 0, "success": 0, "days": []}),
        "brand": defaultdict(lambda: {"total": 0, "success": 0, "days": []}),
        "segment": defaultdict(lambda: {"total": 0, "success": 0, "days": []}),
    }
    for row in rows:
        days = inventory_days(row["purchase_date"], row["sale_date"])
        keys = {
            "model": f"{row['brand']}|{row['model']}".lower(),
            "brand": clean_text(row["brand"]).lower(),
            "segment": price_segment_from_cents(row["sale_price_cents"]),
        }
        for group_name, key in keys.items():
            bucket = groups[group_name][key]
            bucket["total"] += 1
            bucket["success"] += days <= 30
            bucket["days"].append(days)
    return {"prior": prior, "global_total": global_total, "groups": groups}


def predict_vehicle(conn: sqlite3.Connection, vehicle: dict, history: dict | None = None) -> dict:
    history = history or prediction_history(conn)
    settings = get_settings(conn)
    purchase_cents = yuan_to_cents(vehicle.get("purchase_price"))
    current_cents = yuan_to_cents(vehicle.get("current_price") or vehicle.get("expected_price"))
    expected_cents = yuan_to_cents(vehicle.get("expected_price") or vehicle.get("current_price"))
    total_cost_cents = yuan_to_cents(vehicle.get("total_cost"))
    segment = vehicle.get("price_segment") or price_segment_from_cents(current_cents or purchase_cents)
    keys = {
        "model": f"{clean_text(vehicle.get('brand'))}|{clean_text(vehicle.get('model'))}".lower(),
        "brand": clean_text(vehicle.get("brand")).lower(),
        "segment": segment,
    }
    components = []
    day_components = []
    sample_size = 0
    weights = {"model": 5, "brand": 3, "segment": 2}
    for group_name, key in keys.items():
        bucket = history["groups"][group_name].get(key)
        if not bucket or bucket["total"] == 0:
            continue
        probability = smoothed_probability(bucket["success"], bucket["total"], history["prior"], strength=5)
        weight = min(bucket["total"], 10) * weights[group_name]
        components.append((probability, weight))
        day_components.append((sum(bucket["days"]) / len(bucket["days"]), weight))
        sample_size = max(sample_size, bucket["total"])
    probability = (
        sum(value * weight for value, weight in components) / sum(weight for _, weight in components)
        if components
        else history["prior"]
    )
    expected_days = (
        sum(value * weight for value, weight in day_components) / sum(weight for _, weight in day_components)
        if day_components
        else 60.0
    )
    reasons = []
    condition = clean_text(vehicle.get("condition_level")).upper()
    if condition in {"A", "优秀"}:
        probability += 0.05
        expected_days -= 5
        reasons.append("车况较好")
    elif condition in {"C", "一般"}:
        probability -= 0.06
        expected_days += 8
        reasons.append("车况增加成交阻力")
    mileage = parse_int(vehicle.get("mileage")) or 0
    if mileage >= 200_000:
        probability -= 0.08
        expected_days += 12
        reasons.append("里程超过20万公里")
    elif mileage >= 150_000:
        probability -= 0.04
        expected_days += 6
        reasons.append("里程偏高")
    license_year = parse_int(vehicle.get("license_year"))
    if license_year and date.today().year - license_year >= 10:
        probability -= 0.05
        expected_days += 8
        reasons.append("车龄超过10年")
    if expected_cents > 0 and current_cents > 0:
        price_ratio = current_cents / expected_cents
        if price_ratio <= 0.95:
            probability += 0.05
            expected_days -= 5
            reasons.append("当前售价低于预期价")
        elif price_ratio >= 1.05:
            probability -= 0.06
            expected_days += 7
            reasons.append("当前售价高于预期价")
    current_inventory_days = int(vehicle.get("inventory_days") or 0)
    if current_inventory_days >= settings["inventory_critical_days"]:
        probability -= 0.15
        expected_days += 15
        reasons.append("已进入严重超期库存")
    elif current_inventory_days >= settings["inventory_warning_days"]:
        probability -= 0.08
        expected_days += 8
        reasons.append("已进入库存预警")
    probability = round(clamp(probability, 0.05, 0.95), 4)
    expected_days = round(clamp(expected_days, 15, 180), 1)
    estimated_profit_cents = current_cents - purchase_cents - total_cost_cents
    expected_profit_rate = profit_rate(estimated_profit_cents, purchase_cents)
    capital_cost_cents = int(purchase_cents * settings["daily_capital_rate"] * expected_days)
    expected_value_cents = int(estimated_profit_cents * probability - capital_cost_cents)
    confidence = "高" if sample_size >= 20 else "中" if sample_size >= 5 else "低"
    if not reasons:
        reasons.append("主要依据历史品牌、车型和价位段表现")
    return {
        "id": vehicle.get("id"),
        "car_code": vehicle.get("car_code"),
        "brand": clean_text(vehicle.get("brand")),
        "model": clean_text(vehicle.get("model")),
        "price_segment": segment,
        "probability_30_days": probability,
        "probability_percent": round(probability * 100, 1),
        "expected_inventory_days": expected_days,
        "estimated_profit": cents_to_yuan(estimated_profit_cents),
        "estimated_profit_rate": expected_profit_rate,
        "estimated_capital_cost": cents_to_yuan(capital_cost_cents),
        "expected_value": cents_to_yuan(expected_value_cents),
        "score": saleability_score(probability, expected_profit_rate, expected_days),
        "sample_size": sample_size,
        "confidence": confidence,
        "reasons": reasons,
    }


def car_predictions(conn: sqlite3.Connection) -> list[dict]:
    history = prediction_history(conn)
    cars = [car for car in serialized_cars(conn) if car["status"] in ACTIVE_STOCK_STATUSES]
    predictions = [predict_vehicle(conn, car, history) for car in cars]
    return sorted(predictions, key=lambda item: item["score"], reverse=True)


def candidate_prediction(conn: sqlite3.Connection, payload: dict) -> dict:
    brand = clean_text(payload.get("brand"))
    model = clean_text(payload.get("model"))
    if not brand or not model:
        raise ValueError("候选车辆的品牌和车型不能为空")
    purchase_price = yuan_to_cents(payload.get("purchase_price"))
    expected_price = yuan_to_cents(payload.get("expected_price"))
    if purchase_price <= 0 or expected_price <= 0:
        raise ValueError("候选车辆的购入价和预计售价必须大于 0")
    vehicle = {
        "brand": brand,
        "model": model,
        "license_year": payload.get("license_year"),
        "mileage": payload.get("mileage"),
        "condition_level": payload.get("condition_level"),
        "purchase_price": cents_to_yuan(purchase_price),
        "expected_price": cents_to_yuan(expected_price),
        "current_price": cents_to_yuan(expected_price),
        "total_cost": float(payload.get("expected_extra_cost") or 0),
        "inventory_days": 0,
        "price_segment": price_segment_from_cents(expected_price),
    }
    result = predict_vehicle(conn, vehicle)
    result["candidate"] = True
    return result


def dashboard(conn: sqlite3.Connection) -> dict:
    today = date.today()
    month_key = today.strftime("%Y-%m")
    settings = get_settings(conn)
    cars = serialized_cars(conn, as_of=today)
    sales = [serialize_sale(row) for row in sale_rows(conn)]
    month_sales = [sale for sale in sales if sale["sale_date"].startswith(month_key)]
    current_inventory = [car for car in cars if car["status"] in ACTIVE_STOCK_STATUSES]
    overdue = [car for car in current_inventory if car["risk_level"] in {"warning", "critical"}]
    critical = [car for car in current_inventory if car["risk_level"] == "critical"]
    total_profit = sum(yuan_to_cents(sale["net_profit"]) for sale in month_sales)
    total_sales = sum(yuan_to_cents(sale["sale_price"]) for sale in month_sales)
    inventory_purchase_cost = sum(yuan_to_cents(car["purchase_price"]) for car in current_inventory)
    inventory_listing_value = sum(yuan_to_cents(car["current_price"]) for car in current_inventory)
    inventory_extra_cost = sum(yuan_to_cents(car["total_cost"]) for car in current_inventory)
    inventory_book_margin = inventory_listing_value - inventory_purchase_cost - inventory_extra_cost
    avg_days = round(sum(sale["inventory_days"] for sale in month_sales) / len(month_sales), 1) if month_sales else 0
    model_counts: dict[str, int] = {}
    model_profit: dict[str, list[int]] = {}
    model_days: dict[str, list[int]] = {}
    cutoff = today - timedelta(days=365)
    for sale in sales:
        sale_day = date.fromisoformat(sale["sale_date"])
        key = f"{sale['brand']} {sale['model']}".strip()
        if sale_day >= cutoff:
            model_counts[key] = model_counts.get(key, 0) + 1
        model_profit.setdefault(key, []).append(yuan_to_cents(sale["net_profit"]))
        model_days.setdefault(key, []).append(sale["inventory_days"])
    hot_models = [{"model": key, "sale_count": value} for key, value in sorted(model_counts.items(), key=lambda item: item[1], reverse=True)[:5]]
    high_profit_models = []
    for key, values in model_profit.items():
        high_profit_models.append({"model": key, "avg_profit": cents_to_yuan(sum(values) // len(values)), "sale_count": len(values)})
    high_profit_models.sort(key=lambda item: item["avg_profit"], reverse=True)
    slow_models = [
        {"model": key, "avg_inventory_days": round(sum(values) / len(values), 1), "sale_count": len(values)}
        for key, values in model_days.items()
    ]
    slow_models.sort(key=lambda item: item["avg_inventory_days"], reverse=True)
    loss_sales = sorted([sale for sale in sales if sale["net_profit"] < 0], key=lambda sale: sale["net_profit"])[:5]
    slow_inventory = sorted(current_inventory, key=lambda car: car["inventory_days"], reverse=True)[:8]
    year_monthly = monthly_statistics(conn, today.year)
    current_month_stats = year_monthly[today.month - 1]
    simulation_case_count = conn.execute(
        """
        SELECT COUNT(*) FROM car_info
        WHERE source_channel='经营模拟数据（瓜子公开成交校准）' AND car_code LIKE 'SIM-%'
        """
    ).fetchone()[0]
    simulation_sale_count = conn.execute(
        """
        SELECT COUNT(*) FROM sale_record s
        JOIN car_info c ON c.id=s.car_id
        WHERE c.source_channel='经营模拟数据（瓜子公开成交校准）' AND c.car_code LIKE 'SIM-%'
        """
    ).fetchone()[0]
    return {
        "month": month_key,
        "settings": settings,
        "current_inventory_count": len(current_inventory),
        "inventory_purchase_cost": cents_to_yuan(inventory_purchase_cost),
        "inventory_listing_value": cents_to_yuan(inventory_listing_value),
        "inventory_extra_cost": cents_to_yuan(inventory_extra_cost),
        "inventory_book_margin": cents_to_yuan(inventory_book_margin),
        "month_sale_count": len(month_sales),
        "month_sale_amount": cents_to_yuan(total_sales),
        "month_net_profit": cents_to_yuan(total_profit),
        "avg_profit": cents_to_yuan(total_profit // len(month_sales)) if month_sales else 0,
        "avg_inventory_days": avg_days,
        "inventory_turnover_rate": current_month_stats["inventory_turnover_rate"],
        "overdue_inventory_count": len(overdue),
        "critical_inventory_count": len(critical),
        "hot_models": hot_models,
        "high_profit_models": high_profit_models[:5],
        "slow_models": slow_models[:5],
        "loss_sales": loss_sales,
        "slow_inventory": slow_inventory,
        "recent_sales": sales[:8],
        "year_monthly": year_monthly,
        "simulation_case_count": simulation_case_count,
        "simulation_sale_count": simulation_sale_count,
    }


def csv_response(rows: list[dict]) -> str:
    output = StringIO()
    if not rows:
        return "\ufeff"
    writer = csv.DictWriter(output, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return "\ufeff" + output.getvalue()


def list_audit_logs(conn: sqlite3.Connection, limit: int = 200) -> list[dict]:
    rows = conn.execute(
        """
        SELECT id, username, action, entity_type, entity_id, detail_json, created_at
        FROM audit_log
        ORDER BY id DESC
        LIMIT ?
        """,
        (max(1, min(limit, 500)),),
    ).fetchall()
    result = []
    for row in rows:
        item = row_to_dict(row)
        try:
            item["details"] = json.loads(item.pop("detail_json") or "{}")
        except json.JSONDecodeError:
            item["details"] = {}
        result.append(item)
    return result


def list_users(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("SELECT id, username, role, created_at FROM users ORDER BY id").fetchall()
    return [
        {
            **row_to_dict(row),
            "role_label": ROLE_LABELS.get(row["role"], row["role"]),
        }
        for row in rows
    ]


def create_user(conn: sqlite3.Connection, payload: dict, operator: str) -> dict:
    username = clean_text(payload.get("username"))
    password = str(payload.get("password") or "")
    role = clean_text(payload.get("role"), "operator")
    if not username or len(username) < 3:
        raise ValueError("用户名至少需要 3 个字符")
    if role not in ROLE_PERMISSIONS:
        raise ValueError("用户角色不在允许范围内")
    validate_password_strength(password)
    password_hash = hash_password(password)
    DEFAULT_PASSWORD_STATUS[password_hash] = False
    cursor = conn.execute(
        "INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
        (username, password_hash, role, now_iso()),
    )
    log_audit(conn, operator, "创建", "用户", cursor.lastrowid, {"username": username, "role": role})
    return next(user for user in list_users(conn) if user["id"] == cursor.lastrowid)


def backup_payload(conn: sqlite3.Connection) -> dict:
    tables = (
        "car_info",
        "sale_record",
        "car_cost",
        "app_settings",
        "car_event",
        "audit_log",
        "agent_conversation",
        "agent_message",
        "valuation_request",
        "valuation_result",
        "valuation_comparable",
        "purchase_draft",
        "valuation_feedback",
        "market_listing",
    )
    data = {}
    for table_name in tables:
        data[table_name] = [row_to_dict(row) for row in conn.execute(f"SELECT * FROM {table_name} ORDER BY id" if table_name not in {"app_settings"} else f"SELECT * FROM {table_name} ORDER BY setting_key")]
    return {
        "format": "car-manager-backup",
        "version": 4,
        "exported_at": now_iso(),
        "database": data,
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "CarManager/1.0"

    def log_message(self, format: str, *args) -> None:
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), format % args))

    def do_GET(self) -> None:
        self.route()

    def do_POST(self) -> None:
        self.route()

    def do_PUT(self) -> None:
        self.route()

    def do_DELETE(self) -> None:
        self.route()

    def route(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)
        try:
            if path == "/" or path == "/index.html":
                return self.serve_static(STATIC_DIR / "index.html")
            if path.startswith("/static/"):
                rel = path.removeprefix("/static/").replace("/", os.sep)
                return self.serve_static(STATIC_DIR / rel)
            if path == "/api/login" and self.command == "POST":
                return self.login()
            if path == "/api/session":
                return self.session()
            username = self.current_user()
            if not username:
                return self.send_json({"error": "未登录或会话已过期"}, HTTPStatus.UNAUTHORIZED)
            with connect_db() as conn:
                user = get_user(conn, username)
            return self.api(path, query, user)
        except ValueError as exc:
            return self.send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except json.JSONDecodeError:
            return self.send_json({"error": "请求 JSON 格式不正确"}, HTTPStatus.BAD_REQUEST)
        except PermissionError as exc:
            return self.send_json({"error": str(exc)}, HTTPStatus.FORBIDDEN)
        except ConflictError as exc:
            return self.send_json({"error": str(exc)}, HTTPStatus.CONFLICT)
        except KeyError as exc:
            return self.send_json({"error": str(exc).strip("'")}, HTTPStatus.NOT_FOUND)
        except sqlite3.IntegrityError as exc:
            return self.send_json({"error": f"数据冲突或重复：{exc}"}, HTTPStatus.CONFLICT)
        except Exception as exc:  # pragma: no cover - defensive boundary
            return self.send_json({"error": f"服务器错误：{exc}"}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def api(self, path: str, query: dict[str, list[str]], user: dict) -> None:
        with connect_db() as conn:
            module = request_module(path)
            if module:
                require_module(user, module)
            elif path not in UNSCOPED_AUTHENTICATED_ROUTES:
                return self.send_json({"error": "接口不存在"}, HTTPStatus.NOT_FOUND)
            if path == "/api/uploads" and self.command == "POST":
                require_permission(user, "write")
                uploaded = self.save_upload()
                log_audit(conn, user["username"], "上传", "文件", None, {"name": uploaded["original_name"]})
                return self.send_json(uploaded, HTTPStatus.CREATED)
            upload_match = re.fullmatch(r"/api/uploads/([a-f0-9]{32}\.(?:jpg|jpeg|png|webp|pdf))", path)
            if upload_match and self.command == "GET":
                require_permission(user, "read")
                return self.serve_upload(upload_match.group(1))
            if path == "/api/meta" and self.command == "GET":
                require_permission(user, "read")
                return self.send_json(
                    {
                        "statuses": CAR_STATUSES,
                        "cost_types": COST_TYPES,
                        "price_segments": [s.label for s in PRICE_SEGMENTS],
                        "roles": ROLE_LABELS,
                        "settings": get_settings(conn) if has_module(user, "system") else {},
                        "agent": agent_status(),
                        "user": user_access_payload(user),
                    }
                )
            if path == "/api/dashboard" and self.command == "GET":
                require_permission(user, "read")
                return self.send_json(dashboard(conn))
            if path == "/api/inventory" and self.command == "GET":
                require_permission(user, "read")
                cars = [car for car in serialized_cars(conn) if car["status"] in UNSOLD_STATUSES]
                cars = filter_cars(cars, query)
                risk = clean_text(first(query, "risk"))
                if risk:
                    cars = [car for car in cars if car["risk_level"] == risk]
                summary = project_inventory_summary_for_user(inventory_summary(conn), user)
                warning_settings = get_settings(conn)
                settings = {
                    "inventory_warning_days": warning_settings["inventory_warning_days"],
                    "inventory_critical_days": warning_settings["inventory_critical_days"],
                }
                return self.send_json(
                    {"items": [project_car_for_user(car, user) for car in cars], "summary": summary, "settings": settings}
                )
            inventory_match = re.fullmatch(r"/api/inventory/(\d+)", path)
            if inventory_match and self.command == "PUT":
                require_permission(user, "write")
                item = update_inventory(conn, int(inventory_match.group(1)), self.read_json(), user["username"])
                return self.send_json(project_car_for_user(item, user))
            event_match = re.fullmatch(r"/api/cars/(\d+)/events", path)
            if event_match and self.command == "GET":
                require_permission(user, "read")
                car_id = int(event_match.group(1))
                item = get_car(conn, car_id)
                if user.get("role") != "admin" and item["status"] not in UNSOLD_STATUSES:
                    raise PermissionError("当前账号不能查看已售车辆轨迹")
                return self.send_json({"items": car_events(conn, car_id)})
            if path == "/api/cars":
                if self.command == "GET":
                    require_permission(user, "read")
                    cars = serialized_cars(conn)
                    if user.get("role") != "admin":
                        cars = [car for car in cars if car["status"] in UNSOLD_STATUSES]
                    return self.send_json({"items": [project_car_for_user(car, user) for car in filter_cars(cars, query)]})
                if self.command == "POST":
                    require_permission(user, "write")
                    item = create_car(conn, self.read_json(), user["username"])
                    return self.send_json(project_car_for_user(item, user), HTTPStatus.CREATED)
            car_match = re.fullmatch(r"/api/cars/(\d+)", path)
            if car_match:
                car_id = int(car_match.group(1))
                if self.command == "GET":
                    require_permission(user, "read")
                    item = get_car(conn, car_id)
                    if user.get("role") != "admin" and item["status"] not in UNSOLD_STATUSES:
                        raise PermissionError("当前账号不能查看已售车辆")
                    return self.send_json(project_car_for_user(item, user))
                if self.command == "PUT":
                    require_permission(user, "write")
                    item = update_car(conn, car_id, self.read_json(), user["username"])
                    return self.send_json(project_car_for_user(item, user))
                if self.command == "DELETE":
                    require_permission(user, "delete")
                    existing = conn.execute("SELECT car_code, brand, model FROM car_info WHERE id=?", (car_id,)).fetchone()
                    if existing is None:
                        raise KeyError("车辆不存在")
                    related = conn.execute(
                        """
                        SELECT
                          (SELECT COUNT(*) FROM sale_record WHERE car_id=?) +
                          (SELECT COUNT(*) FROM car_cost WHERE car_id=?) AS total
                        """,
                        (car_id, car_id),
                    ).fetchone()["total"]
                    if related and first(query, "force") != "1":
                        raise ConflictError("车辆存在关联销售或成本记录；确认后可执行级联删除")
                    log_audit(
                        conn,
                        user["username"],
                        "删除",
                        "车辆",
                        car_id,
                        {"car_code": existing["car_code"], "force": bool(related)},
                    )
                    conn.execute("DELETE FROM car_info WHERE id=?", (car_id,))
                    return self.send_json({"ok": True})
            cost_list_match = re.fullmatch(r"/api/cars/(\d+)/costs", path)
            if cost_list_match:
                car_id = int(cost_list_match.group(1))
                if self.command == "GET":
                    require_permission(user, "read")
                    local_query = {**query, "car_id": [str(car_id)]}
                    return self.send_json({"items": list_costs(conn, local_query)})
                if self.command == "POST":
                    require_permission(user, "write")
                    return self.send_json(create_cost(conn, car_id, self.read_json(), user["username"]), HTTPStatus.CREATED)
            if path == "/api/costs" and self.command == "GET":
                require_permission(user, "read")
                items = list_costs(conn, query)
                total = sum(yuan_to_cents(item["cost_amount"]) for item in items)
                return self.send_json({"items": items, "total_amount": cents_to_yuan(total)})
            cost_match = re.fullmatch(r"/api/costs/(\d+)", path)
            if cost_match:
                cost_id = int(cost_match.group(1))
                if self.command == "PUT":
                    require_permission(user, "write")
                    return self.send_json(update_cost(conn, cost_id, self.read_json(), user["username"]))
                if self.command == "DELETE":
                    require_permission(user, "delete")
                    existing = conn.execute("SELECT car_id, cost_type FROM car_cost WHERE id=?", (cost_id,)).fetchone()
                    if existing is None:
                        raise KeyError("成本记录不存在")
                    log_audit(conn, user["username"], "删除", "成本", cost_id, {"car_id": existing["car_id"], "cost_type": existing["cost_type"]})
                    conn.execute("DELETE FROM car_cost WHERE id=?", (cost_id,))
                    return self.send_json({"ok": True})
            if path == "/api/sales":
                if self.command == "GET":
                    require_permission(user, "read")
                    sales = filter_sales([serialize_sale(row) for row in sale_rows(conn)], query)
                    total_profit = sum(yuan_to_cents(sale["net_profit"]) for sale in sales)
                    return self.send_json({"items": sales, "total_profit": cents_to_yuan(total_profit)})
                if self.command == "POST":
                    require_permission(user, "write")
                    return self.send_json(create_sale(conn, self.read_json(), user["username"]), HTTPStatus.CREATED)
            sale_match = re.fullmatch(r"/api/sales/(\d+)", path)
            if sale_match:
                sale_id = int(sale_match.group(1))
                if self.command == "GET":
                    require_permission(user, "read")
                    return self.send_json(get_sale(conn, sale_id))
                if self.command == "PUT":
                    require_permission(user, "write")
                    return self.send_json(update_sale(conn, sale_id, self.read_json(), user["username"]))
                if self.command == "DELETE":
                    require_permission(user, "delete")
                    row = conn.execute("SELECT car_id, sale_date FROM sale_record WHERE id=?", (sale_id,)).fetchone()
                    if row:
                        conn.execute("DELETE FROM sale_record WHERE id=?", (sale_id,))
                        conn.execute("UPDATE car_info SET status='在售', updated_at=? WHERE id=?", (now_iso(), row["car_id"]))
                        add_car_event(conn, row["car_id"], "撤销销售", user["username"], "已售出", "在售", "", row["sale_date"])
                        log_audit(conn, user["username"], "删除", "销售", sale_id, {"car_id": row["car_id"]})
                    return self.send_json({"ok": True})
            if path == "/api/stats/monthly" and self.command == "GET":
                require_permission(user, "read")
                year = int(first(query, "year") or date.today().year)
                return self.send_json({"items": monthly_statistics(conn, year)})
            if path == "/api/stats/model" and self.command == "GET":
                require_permission(user, "read")
                return self.send_json({"items": group_model_history(conn, first(query, "model") or "")})
            if path == "/api/stats/segments" and self.command == "GET":
                require_permission(user, "read")
                return self.send_json({"items": segment_statistics(conn)})
            if path == "/api/stats/brands" and self.command == "GET":
                require_permission(user, "read")
                return self.send_json({"items": brand_statistics(conn)})
            if path == "/api/predictions/cars" and self.command == "GET":
                require_permission(user, "read")
                return self.send_json({"items": car_predictions(conn)})
            if path == "/api/predictions/candidate" and self.command == "POST":
                require_permission(user, "write")
                return self.send_json(candidate_prediction(conn, self.read_json()))
            if path == "/api/agent/status" and self.command == "GET":
                require_permission(user, "read")
                return self.send_json(agent_status())
            if path == "/api/market/listings" and self.command == "GET":
                require_permission(user, "read")
                return self.send_json(
                    list_market_records(
                        conn,
                        brand=first(query, "brand") or "",
                        model=first(query, "model") or "",
                        source_name=first(query, "source") or "",
                        limit=int(first(query, "limit") or 100),
                    )
                )
            if path == "/api/agent/conversations":
                if self.command == "GET":
                    require_permission(user, "read")
                    return self.send_json(
                        {"items": list_conversations(conn, user["username"], int(first(query, "limit") or 50))}
                    )
                if self.command == "POST":
                    require_permission(user, "write")
                    item = create_conversation(conn, user["username"], clean_text(self.read_json().get("title")))
                    log_audit(conn, user["username"], "创建", "Agent会话", item["id"])
                    return self.send_json(item, HTTPStatus.CREATED)
            agent_message_match = re.fullmatch(r"/api/agent/conversations/(\d+)/messages", path)
            if agent_message_match and self.command == "POST":
                require_permission(user, "write")
                conversation_id = int(agent_message_match.group(1))
                result = process_agent_message(
                    conn,
                    conversation_id,
                    user["username"],
                    clean_text(self.read_json().get("content")),
                )
                log_audit(
                    conn,
                    user["username"],
                    "调用",
                    "Agent估价",
                    conversation_id,
                    {
                        "state": result.get("payload", {}).get("state"),
                        "result_id": result.get("payload", {}).get("result_id"),
                    },
                )
                return self.send_json(result, HTTPStatus.CREATED)
            agent_conversation_match = re.fullmatch(r"/api/agent/conversations/(\d+)", path)
            if agent_conversation_match:
                conversation_id = int(agent_conversation_match.group(1))
                if self.command == "GET":
                    require_permission(user, "read")
                    return self.send_json(get_conversation(conn, conversation_id, user["username"]))
                if self.command == "DELETE":
                    require_permission(user, "write")
                    result = archive_conversation(conn, conversation_id, user["username"])
                    log_audit(conn, user["username"], "归档", "Agent会话", conversation_id)
                    return self.send_json(result)
            agent_draft_match = re.fullmatch(r"/api/agent/valuations/(\d+)/draft", path)
            if agent_draft_match and self.command == "POST":
                require_permission(user, "write")
                result_id = int(agent_draft_match.group(1))
                draft = save_valuation_draft(conn, result_id, user["username"])
                if draft["created"]:
                    log_audit(conn, user["username"], "创建", "采购草稿", draft["id"], {"result_id": result_id})
                status = HTTPStatus.CREATED if draft["created"] else HTTPStatus.OK
                return self.send_json(draft, status)
            agent_feedback_match = re.fullmatch(r"/api/agent/valuations/(\d+)/feedback", path)
            if agent_feedback_match and self.command == "POST":
                require_permission(user, "write")
                result_id = int(agent_feedback_match.group(1))
                feedback = record_valuation_feedback(
                    conn,
                    result_id,
                    user["username"],
                    self.read_json(),
                )
                log_audit(conn, user["username"], "反馈", "Agent估价", result_id, feedback)
                return self.send_json(feedback)
            if path == "/api/settings":
                if self.command == "GET":
                    require_permission(user, "read")
                    return self.send_json(get_settings(conn))
                if self.command == "PUT":
                    require_permission(user, "settings")
                    settings = update_settings(conn, self.read_json())
                    log_audit(conn, user["username"], "更新", "系统设置", None, settings)
                    return self.send_json(settings)
            if path == "/api/account/password" and self.command == "PUT":
                payload = self.read_json()
                current_password = str(payload.get("current_password") or "")
                new_password = str(payload.get("new_password") or "")
                row = conn.execute("SELECT id, password_hash FROM users WHERE username=?", (user["username"],)).fetchone()
                if row is None or not verify_password(current_password, row["password_hash"]):
                    raise ValueError("当前密码不正确")
                validate_password_strength(new_password)
                new_hash = hash_password(new_password)
                DEFAULT_PASSWORD_STATUS[new_hash] = False
                conn.execute("UPDATE users SET password_hash=? WHERE id=?", (new_hash, row["id"]))
                log_audit(conn, user["username"], "修改密码", "用户", row["id"])
                return self.send_json({"ok": True})
            if path == "/api/users":
                require_permission(user, "users")
                if self.command == "GET":
                    return self.send_json({"items": list_users(conn)})
                if self.command == "POST":
                    return self.send_json(create_user(conn, self.read_json(), user["username"]), HTTPStatus.CREATED)
            user_match = re.fullmatch(r"/api/users/(\d+)", path)
            if user_match and self.command == "DELETE":
                require_permission(user, "users")
                user_id = int(user_match.group(1))
                target = conn.execute("SELECT id, username, role FROM users WHERE id=?", (user_id,)).fetchone()
                if target is None:
                    raise KeyError("用户不存在")
                if target["username"] == user["username"]:
                    raise ConflictError("不能删除当前登录账号")
                if target["role"] == "admin":
                    admin_count = conn.execute("SELECT COUNT(*) FROM users WHERE role='admin'").fetchone()[0]
                    if admin_count <= 1:
                        raise ConflictError("系统至少需要保留一名管理员")
                log_audit(conn, user["username"], "删除", "用户", user_id, {"username": target["username"]})
                conn.execute("DELETE FROM users WHERE id=?", (user_id,))
                return self.send_json({"ok": True})
            if path == "/api/audit" and self.command == "GET":
                require_permission(user, "settings")
                return self.send_json({"items": list_audit_logs(conn, int(first(query, "limit") or 200))})
            export_match = re.fullmatch(r"/api/export/(cars|sales|costs)", path)
            if export_match and self.command == "GET":
                require_permission(user, "export")
                return self.export_csv(conn, export_match.group(1))
            if path == "/api/export/backup" and self.command == "GET":
                require_permission(user, "settings")
                log_audit(conn, user["username"], "导出", "整库备份")
                return self.export_backup(conn)
        return self.send_json({"error": "接口不存在"}, HTTPStatus.NOT_FOUND)

    def login(self) -> None:
        client_ip = self.client_address[0]
        if not login_is_allowed(client_ip):
            return self.send_json({"error": "登录失败次数过多，请 10 分钟后再试"}, HTTPStatus.TOO_MANY_REQUESTS)
        payload = self.read_json()
        username = clean_text(payload.get("username"))
        password = str(payload.get("password") or "")
        with connect_db() as conn:
            row = conn.execute("SELECT username, password_hash, role FROM users WHERE username=?", (username,)).fetchone()
            if row is not None and verify_password(password, row["password_hash"]):
                DEFAULT_PASSWORD_STATUS[row["password_hash"]] = password == "admin123456"
                log_audit(conn, row["username"], "登录", "会话")
                user = get_user(conn, row["username"])
            else:
                user = None
        if user is None:
            record_login_failure(client_ip)
            return self.send_json({"error": "用户名或密码错误"}, HTTPStatus.UNAUTHORIZED)
        clear_login_failures(client_ip)
        token = sign_session(user["username"])
        cookie = http.cookies.SimpleCookie()
        cookie[SESSION_COOKIE] = token
        cookie[SESSION_COOKIE]["path"] = "/"
        cookie[SESSION_COOKIE]["httponly"] = True
        cookie[SESSION_COOKIE]["samesite"] = "Lax"
        cookie[SESSION_COOKIE]["max-age"] = str(SESSION_SECONDS)
        if os.environ.get("COOKIE_SECURE") == "1" or self.headers.get("X-Forwarded-Proto") == "https":
            cookie[SESSION_COOKIE]["secure"] = True
        return self.send_json(
            user_access_payload(user),
            headers=[("Set-Cookie", cookie.output(header="").strip())],
        )

    def session(self) -> None:
        if self.command == "GET":
            username = self.current_user()
            if not username:
                return self.send_json({"authenticated": False}, HTTPStatus.UNAUTHORIZED)
            with connect_db() as conn:
                user = get_user(conn, username)
            return self.send_json(
                {"authenticated": True, **user_access_payload(user)}
            )
        if self.command == "DELETE":
            cookie = http.cookies.SimpleCookie()
            cookie[SESSION_COOKIE] = ""
            cookie[SESSION_COOKIE]["path"] = "/"
            cookie[SESSION_COOKIE]["max-age"] = "0"
            return self.send_json({"ok": True}, headers=[("Set-Cookie", cookie.output(header="").strip())])
        return self.send_json({"error": "方法不允许"}, HTTPStatus.METHOD_NOT_ALLOWED)

    def export_csv(self, conn: sqlite3.Connection, table: str) -> None:
        if table == "cars":
            rows = serialized_cars(conn)
            filename = "cars.csv"
        elif table == "sales":
            rows = [serialize_sale(row) for row in sale_rows(conn)]
            filename = "sales.csv"
        else:
            rows = [
                serialize_cost(row)
                for row in conn.execute(
                    """
                    SELECT cc.*, c.car_code, c.brand, c.model
                    FROM car_cost cc
                    JOIN car_info c ON c.id = cc.car_id
                    ORDER BY cc.cost_date DESC, cc.id DESC
                    """
                ).fetchall()
            ]
            filename = "costs.csv"
        body = csv_response(rows).encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_security_headers()
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def export_backup(self, conn: sqlite3.Connection) -> None:
        body = json.dumps(backup_payload(conn), ensure_ascii=False, indent=2).encode("utf-8")
        filename = f"car-manager-backup-{date.today().isoformat()}.json"
        self.send_response(HTTPStatus.OK)
        self.send_security_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def save_upload(self) -> dict:
        content_type = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in content_type:
            raise ValueError("文件上传必须使用 multipart/form-data")
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0 or length > MAX_UPLOAD_BYTES + 512 * 1024:
            raise ValueError("上传文件不能为空，且单文件不能超过 8MB")
        raw = self.rfile.read(length)
        message = BytesParser(policy=email.policy.default).parsebytes(
            f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("ascii") + raw
        )
        file_part = next((part for part in message.iter_parts() if part.get_filename()), None)
        if file_part is None:
            raise ValueError("未找到上传文件")
        original_name = Path(file_part.get_filename()).name
        extension = Path(original_name).suffix.lower()
        expected_type = ALLOWED_UPLOADS.get(extension)
        if expected_type is None:
            raise ValueError("仅允许上传 JPG、PNG、WebP 或 PDF 文件")
        payload = file_part.get_payload(decode=True) or b""
        if not payload or len(payload) > MAX_UPLOAD_BYTES:
            raise ValueError("上传文件不能为空，且单文件不能超过 8MB")
        if not upload_signature_matches(extension, payload):
            raise ValueError("文件内容与扩展名不匹配")
        declared_type = file_part.get_content_type()
        if declared_type not in {expected_type, "application/octet-stream"}:
            raise ValueError("文件扩展名与内容类型不一致")
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        stored_name = f"{secrets.token_hex(16)}{extension}"
        target = (UPLOAD_DIR / stored_name).resolve()
        if not target.is_relative_to(UPLOAD_DIR.resolve()):
            raise ValueError("上传文件名不合法")
        target.write_bytes(payload)
        return {
            "url": f"/api/uploads/{stored_name}",
            "original_name": original_name,
            "size": len(payload),
            "content_type": expected_type,
        }

    def serve_upload(self, filename: str) -> None:
        path = (UPLOAD_DIR / filename).resolve()
        if not path.is_relative_to(UPLOAD_DIR.resolve()) or not path.exists() or not path.is_file():
            raise KeyError("上传文件不存在")
        body = path.read_bytes()
        content_type = ALLOWED_UPLOADS.get(path.suffix.lower(), "application/octet-stream")
        self.send_response(HTTPStatus.OK)
        self.send_security_headers()
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Disposition", f'inline; filename="{filename}"')
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def current_user(self) -> str | None:
        cookie_header = self.headers.get("Cookie", "")
        cookie = http.cookies.SimpleCookie()
        cookie.load(cookie_header)
        morsel = cookie.get(SESSION_COOKIE)
        return verify_session(morsel.value if morsel else None)

    def read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length == 0:
            return {}
        if length > 2 * 1024 * 1024:
            raise ValueError("请求体不能超过 2MB")
        raw = self.rfile.read(length)
        payload = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("请求 JSON 必须是对象")
        return payload

    def send_json(self, payload: object, status: HTTPStatus = HTTPStatus.OK, headers: list[tuple[str, str]] | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_security_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        for key, value in headers or []:
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def serve_static(self, path: Path) -> None:
        resolved = path.resolve()
        if not resolved.is_relative_to(STATIC_DIR.resolve()) or not resolved.exists() or not resolved.is_file():
            return self.send_json({"error": "文件不存在"}, HTTPStatus.NOT_FOUND)
        body = resolved.read_bytes()
        content_type = mimetypes.guess_type(str(resolved))[0] or "application/octet-stream"
        self.send_response(HTTPStatus.OK)
        self.send_security_headers()
        self.send_header("Content-Type", f"{content_type}; charset=utf-8" if content_type.startswith("text/") else content_type)
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: https:; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="车管家 Web 服务")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    parser.add_argument("--init-only", action="store_true")
    args = parser.parse_args(argv)
    init_db()
    if args.init_only:
        print(f"数据库已初始化：{DB_PATH}")
        return 0
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"车管家已启动：http://{args.host}:{args.port}")
    print(f"数据库：{DB_PATH}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
