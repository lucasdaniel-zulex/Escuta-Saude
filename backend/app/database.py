import math
import os
from decimal import Decimal
from typing import Any

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

load_dotenv()


def _build_readonly_url() -> str | URL:
    explicit_url = os.getenv("DATABASE_URL", "").strip()
    if explicit_url:
        return explicit_url
    return URL.create(
        drivername="postgresql+psycopg2",
        username=os.environ["READONLY_DB_USER"],
        password=os.environ["READONLY_DB_PASSWORD"],
        host=os.getenv("POSTGRES_HOST", "localhost").strip(),
        port=int(os.getenv("POSTGRES_PORT", "5432").strip()),
        database=os.environ["POSTGRES_DB"],
    )


engine = create_engine(
    _build_readonly_url(),
    pool_size=5,
    max_overflow=10,
    pool_pre_ping=True,
    connect_args={
        "options": "-c default_transaction_read_only=on -c statement_timeout=10000 -c search_path=semantic,public"
    },
)


def _sanitize_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        f = float(value)
        return f if math.isfinite(f) else None
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    return value


def fetch_all(sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(text(sql), params or {}).mappings().all()
    return [{k: _sanitize_value(v) for k, v in row.items()} for row in rows]


def fetch_one(sql: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
    rows = fetch_all(sql, params)
    return rows[0] if rows else None