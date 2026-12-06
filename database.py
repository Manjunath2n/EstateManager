"""SQLite schema, connection helper and seed data for Estate Manager."""
from __future__ import annotations

import json
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

DB_PATH = Path(os.getenv("ESTATE_DB_PATH", Path(__file__).parent / "estate.db"))

ESTATE_MANAGER_PHONE = "+919800000000"
UNKNOWN_TEST_PHONE = "+919999999999"

SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    role TEXT NOT NULL CHECK (role IN ('OWNER','PLUMBER','ELECTRICIAN','TENANT')),
    name TEXT NOT NULL,
    phone TEXT NOT NULL UNIQUE,
    flat_number TEXT,
    aliases TEXT DEFAULT '',
    preferred_language TEXT DEFAULT 'English',
    monthly_rent INTEGER DEFAULT 0,
    security_deposit INTEGER DEFAULT 0,
    arrears_amount INTEGER DEFAULT 0,
    rent_status TEXT DEFAULT 'NA' CHECK (rent_status IN ('PAID','PENDING','OVERDUE','NA')),
    last_language TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_profile_id INTEGER REFERENCES profiles(id),
    sender_phone TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN ('RENT_PAYMENT','MAINTENANCE','VACATE_NOTICE','OTHER_INFO',
                                               'WATER_MOTOR')),
    sub_category TEXT CHECK (sub_category IN ('PLUMBING','ELECTRICAL','GENERAL') OR sub_category IS NULL),
    status TEXT NOT NULL CHECK (status IN ('PENDING_OWNER_APPROVAL','APPROVED','HELD_BY_RULE',
                                           'NEEDS_CLARIFICATION','REJECTED','RESOLVED')),
    confidence_score REAL DEFAULT 0,
    extracted_json TEXT DEFAULT '{}',
    assigned_vendor_id INTEGER REFERENCES profiles(id),
    draft_reply TEXT,
    reply_language TEXT,
    guardrail_status TEXT DEFAULT 'PASS' CHECK (guardrail_status IN ('PASS','BLOCKED')),
    sie_trace_json TEXT DEFAULT '[]',
    attachment_url TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_phone TEXT NOT NULL,
    sender TEXT NOT NULL CHECK (sender IN ('USER','ESTATE_MANAGER')),
    text TEXT DEFAULT '',
    attachment_url TEXT,
    attachment_type TEXT CHECK (attachment_type IN ('image','audio','pdf') OR attachment_type IS NULL),
    ticket_id INTEGER REFERENCES tickets(id),
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS iot_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    electricity_on INTEGER NOT NULL DEFAULT 1 CHECK (electricity_on IN (0,1)),
    sump_level INTEGER NOT NULL DEFAULT 75 CHECK (sump_level IN (0,25,50,75,100)),
    overhead_level INTEGER NOT NULL DEFAULT 25 CHECK (overhead_level IN (0,25,50,75,100)),
    motor_on INTEGER NOT NULL DEFAULT 0 CHECK (motor_on IN (0,1)),
    updated_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS iot_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event TEXT NOT NULL,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE INDEX IF NOT EXISTS idx_messages_phone ON messages(profile_phone, id);
CREATE INDEX IF NOT EXISTS idx_tickets_sender ON tickets(sender_phone, id);
"""

SEED_PROFILES = [
    dict(role="OWNER", name="Vikram Mehta", phone="+919800000001", preferred_language="English", rent_status="NA"),
    dict(role="PLUMBER", name="Ramesh Plumber", phone="+919800000002", preferred_language="Hinglish", rent_status="NA"),
    dict(role="ELECTRICIAN", name="Suresh Electrician", phone="+919800000003", preferred_language="Hinglish",
         rent_status="NA"),
    dict(role="TENANT", name="Rajesh Sharma", phone="+919845000101", flat_number="B-304",
         aliases="Sharma ji, B-wing 3rd floor, Anita Sharma", preferred_language="Hindi",
         monthly_rent=22000, security_deposit=66000, arrears_amount=0, rent_status="PENDING"),
    dict(role="TENANT", name="Priya Nair", phone="+919845000102", flat_number="C-102",
         aliases="Priya, corner flat C block, Nair family", preferred_language="Kannada",
         monthly_rent=24000, security_deposit=72000, arrears_amount=24000, rent_status="OVERDUE"),
]

WELCOME = {
    "OWNER": "Namaste Vikram ji. I'm your Estate Manager. Tenant requests that need your decision will appear "
             "here with one-tap buttons. You can also ask me things like \"who has paid rent?\" or \"open tickets\".",
    "PLUMBER": "Namaste Ramesh ji. Plumbing jobs approved by the owner will be sent here. Reply with your visit "
               "time, quote (e.g. \"₹800 lagega\"), \"can't come\" or \"done\".",
    "ELECTRICIAN": "Namaste Suresh ji. Electrical jobs approved by the owner will be sent here. Reply with your "
                   "visit time, quote, \"can't come\" or \"done\".",
}


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


@contextmanager
def get_db() -> Iterator[sqlite3.Connection]:
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def _migrate_ticket_categories() -> None:
    """Older databases have a tickets CHECK constraint without WATER_MOTOR. SQLite cannot alter a CHECK
    constraint, so rebuild the table (official 12-step procedure) after taking a file backup."""
    if not DB_PATH.exists():
        return
    conn = _connect()
    try:
        row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='tickets'").fetchone()
        if not row or "WATER_MOTOR" in row[0]:
            return
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        backup = DB_PATH.with_suffix(".db.bak")
        if not backup.exists():
            dst = sqlite3.connect(backup)
            conn.backup(dst)
            dst.close()
        new_sql = re.sub(r"(?is)^CREATE TABLE\s+(IF NOT EXISTS\s+)?\"?tickets\"?", "CREATE TABLE tickets_new",
                         row[0], count=1)
        new_sql = re.sub(r"'OTHER_INFO'\s*\)", "'OTHER_INFO','WATER_MOTOR')", new_sql, count=1)
        if "'RESOLVED'" not in new_sql:
            new_sql = new_sql.replace("'REJECTED')", "'REJECTED','RESOLVED')", 1)
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("BEGIN")
        conn.execute(new_sql)
        conn.execute("INSERT INTO tickets_new SELECT * FROM tickets")
        conn.execute("DROP TABLE tickets")
        conn.execute("ALTER TABLE tickets_new RENAME TO tickets")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tickets_sender ON tickets(sender_phone, id)")
        conn.execute("COMMIT")
        conn.execute("PRAGMA foreign_keys = ON")
        print(f"[estate-manager] migrated tickets table (backup: {backup.name})")
    finally:
        conn.close()


def _add_missing_columns(db: sqlite3.Connection) -> None:
    cols = {r[1] for r in db.execute("PRAGMA table_info(profiles)")}
    if "last_language" not in cols:  # language the person last wrote in; used for messages we send them later
        db.execute("ALTER TABLE profiles ADD COLUMN last_language TEXT")


def _seed(db: sqlite3.Connection) -> None:
    db.execute("INSERT OR IGNORE INTO iot_state (id, electricity_on, sump_level, overhead_level, motor_on) "
               "VALUES (1, 1, 75, 25, 0)")
    if db.execute("SELECT COUNT(*) FROM profiles").fetchone()[0]:
        return
    for p in SEED_PROFILES:
        cols = ",".join(p.keys())
        qs = ",".join("?" for _ in p)
        db.execute(f"INSERT INTO profiles ({cols}) VALUES ({qs})", tuple(p.values()))
    for p in SEED_PROFILES:
        text = WELCOME.get(p["role"])
        if p["role"] == "TENANT":
            text = (f"Namaste {p['name']}. This is the Estate Manager for your flat {p['flat_number']}. "
                    "Send rent screenshots, voice notes, photos of issues or any question here.")
        add_message(db, p["phone"], "ESTATE_MANAGER", text)


def init_db() -> None:
    _migrate_ticket_categories()
    with get_db() as db:
        db.executescript(SCHEMA)
        _add_missing_columns(db)
        _seed(db)


def reset_db() -> None:
    """Wipe all demo data (profiles, chats, tickets, IoT history) and seed a fresh application."""
    conn = _connect()
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("BEGIN")
        for table in ("messages", "tickets", "iot_events", "iot_state", "profiles"):
            conn.execute(f"DELETE FROM {table}")
        conn.execute("DELETE FROM sqlite_sequence")
        _seed(conn)
        conn.execute("COMMIT")
        conn.execute("PRAGMA foreign_keys = ON")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# ---------------------------------------------------------------- profiles
def get_profiles(db: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = db.execute(
        "SELECT * FROM profiles ORDER BY CASE role WHEN 'OWNER' THEN 0 WHEN 'PLUMBER' THEN 1 "
        "WHEN 'ELECTRICIAN' THEN 2 ELSE 3 END, id"
    ).fetchall()
    return [dict(r) for r in rows]


def get_tenants(db: sqlite3.Connection) -> list[dict[str, Any]]:
    return [dict(r) for r in db.execute("SELECT * FROM profiles WHERE role='TENANT' ORDER BY flat_number")]


def get_profile_by_phone(db: sqlite3.Connection, phone: str) -> dict[str, Any] | None:
    return row_to_dict(db.execute("SELECT * FROM profiles WHERE phone=?", (phone,)).fetchone())


def get_profile(db: sqlite3.Connection, pid: int | None) -> dict[str, Any] | None:
    if pid is None:
        return None
    return row_to_dict(db.execute("SELECT * FROM profiles WHERE id=?", (pid,)).fetchone())


def get_by_role(db: sqlite3.Connection, role: str) -> dict[str, Any] | None:
    return row_to_dict(db.execute("SELECT * FROM profiles WHERE role=? ORDER BY id LIMIT 1", (role,)).fetchone())


def set_last_language(db: sqlite3.Connection, phone: str, language: str | None) -> None:
    if language:
        db.execute("UPDATE profiles SET last_language=? WHERE phone=?", (language, phone))


def language_for(profile: dict | None, default: str = "English") -> str:
    """Language to use when we write to someone first (approvals, dispatches): how they last wrote to us."""
    if not profile:
        return default
    return profile.get("last_language") or profile.get("preferred_language") or default


# ---------------------------------------------------------------- messages
def add_message(db: sqlite3.Connection, phone: str, sender: str, text: str = "",
                attachment_url: str | None = None, attachment_type: str | None = None,
                ticket_id: int | None = None) -> int:
    cur = db.execute(
        "INSERT INTO messages (profile_phone, sender, text, attachment_url, attachment_type, ticket_id, created_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (phone, sender, text or "", attachment_url, attachment_type, ticket_id, now_str()),
    )
    return int(cur.lastrowid)


def get_messages(db: sqlite3.Connection, phone: str, after_id: int = 0) -> list[dict[str, Any]]:
    rows = db.execute(
        "SELECT * FROM messages WHERE profile_phone=? AND id>? ORDER BY id", (phone, after_id)
    ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------- tickets
def create_ticket(db: sqlite3.Connection, **fields: Any) -> int:
    for k in ("extracted_json", "sie_trace_json"):
        if k in fields and not isinstance(fields[k], str):
            fields[k] = json.dumps(fields[k], ensure_ascii=False, default=str)
    fields.setdefault("created_at", now_str())
    cols = ",".join(fields.keys())
    qs = ",".join("?" for _ in fields)
    cur = db.execute(f"INSERT INTO tickets ({cols}) VALUES ({qs})", tuple(fields.values()))
    return int(cur.lastrowid)


def update_ticket(db: sqlite3.Connection, ticket_id: int, **fields: Any) -> None:
    for k in ("extracted_json", "sie_trace_json"):
        if k in fields and not isinstance(fields[k], str):
            fields[k] = json.dumps(fields[k], ensure_ascii=False, default=str)
    sets = ",".join(f"{k}=?" for k in fields)
    db.execute(f"UPDATE tickets SET {sets} WHERE id=?", (*fields.values(), ticket_id))


# ---------------------------------------------------------------- IoT water system
def get_iot(db: sqlite3.Connection) -> dict[str, Any]:
    r = dict(db.execute("SELECT * FROM iot_state WHERE id=1").fetchone())
    r["electricity_on"] = bool(r["electricity_on"])
    r["motor_on"] = bool(r["motor_on"])
    return r


def set_iot(db: sqlite3.Connection, **fields: Any) -> None:
    allowed = {"electricity_on", "sump_level", "overhead_level", "motor_on"}
    fields = {k: (int(v) if isinstance(v, bool) else v) for k, v in fields.items() if k in allowed}
    if not fields:
        return
    sets = ",".join(f"{k}=?" for k in fields)
    db.execute(f"UPDATE iot_state SET {sets}, updated_at=? WHERE id=1", (*fields.values(), now_str()))


def add_iot_event(db: sqlite3.Connection, event: str) -> None:
    db.execute("INSERT INTO iot_events (event, created_at) VALUES (?,?)", (event, now_str()))


def get_iot_events(db: sqlite3.Connection, limit: int = 12) -> list[dict[str, Any]]:
    return [dict(r) for r in db.execute("SELECT * FROM iot_events ORDER BY id DESC LIMIT ?", (limit,))]


def get_ticket(db: sqlite3.Connection, ticket_id: int) -> dict[str, Any] | None:
    t = row_to_dict(db.execute("SELECT * FROM tickets WHERE id=?", (ticket_id,)).fetchone())
    if t:
        t["extracted"] = json.loads(t.get("extracted_json") or "{}")
        t["trace"] = json.loads(t.get("sie_trace_json") or "[]")
    return t
