"""Database connection and schema helpers."""
from __future__ import annotations

import math
import sqlite3
from pathlib import Path

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"
QUERY_DIR = SQL_DIR / "queries"
SCHEMA_FILES = ("01_schema.sql", "02_views.sql")

EARTH_RADIUS_M = 6_371_000.0


def haversine_m(lat1, lon1, lat2, lon2):
    """Great-circle distance in metres. Returns NULL if any argument is NULL.

    SQLite has no built-in trigonometry that is guaranteed to exist, so the
    distance is registered as a user-defined SQL function (see connect()).
    """
    if lat1 is None or lon1 is None or lat2 is None or lon2 is None:
        return None
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return EARTH_RADIUS_M * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def connect(path=":memory:", read_only=False) -> sqlite3.Connection:
    """Open a database. Foreign keys are enforced and haversine() is available in SQL."""
    if read_only:
        target = Path(path).resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(target, uri=True)
    else:
        conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")   # off by default in SQLite!
    conn.create_function("haversine", 4, haversine_m, deterministic=True)
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    """Create tables and (re)create the views. Safe to run more than once."""
    for name in SCHEMA_FILES:
        conn.executescript((SQL_DIR / name).read_text(encoding="utf-8"))
    conn.commit()


def list_queries() -> list[str]:
    return sorted(p.stem for p in QUERY_DIR.glob("*.sql"))


def load_query(name: str) -> str:
    path = QUERY_DIR / f"{name}.sql"
    if not path.exists():
        raise FileNotFoundError(f"Unknown query '{name}'. Available: {', '.join(list_queries())}")
    return path.read_text(encoding="utf-8")
