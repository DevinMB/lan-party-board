"""SQLite WAL database layer for OMACON LAN Hub & Wallboard v2."""
import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from app.config import settings

_db_lock = threading.RLock()
_db_local = threading.local()
_db_path_override: Path | None = None


def set_db_path(path: Path | str | None) -> None:
    global _db_path_override
    _db_path_override = Path(path) if path is not None else None


def get_db_path() -> Path:
    if _db_path_override is not None:
        _db_path_override.parent.mkdir(parents=True, exist_ok=True)
        return _db_path_override
    return settings.db_path


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(get_db_path()), timeout=10.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


@contextmanager
def db_session() -> Iterator[sqlite3.Connection]:
    with _db_lock:
        existing = getattr(_db_local, "conn", None)
        if existing is not None:
            yield existing
            return
        conn = _connect()
        _db_local.conn = conn
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            _db_local.conn = None
            conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    tag TEXT NOT NULL UNIQUE COLLATE NOCASE,
    emoji TEXT NOT NULL DEFAULT '🦊',
    color_idx INTEGER NOT NULL DEFAULT 0,
    pin_hash TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT 'player',
    points INTEGER NOT NULL DEFAULT 50,
    lifetime_points INTEGER NOT NULL DEFAULT 50,
    blob_best INTEGER NOT NULL DEFAULT 0,
    td_score INTEGER NOT NULL DEFAULT 0,
    beers INTEGER NOT NULL DEFAULT 0,
    gummies INTEGER NOT NULL DEFAULT 0,
    farm_score INTEGER NOT NULL DEFAULT 0,
    vampire_score INTEGER NOT NULL DEFAULT 0,
    pet_score INTEGER NOT NULL DEFAULT 0,
    siege_score INTEGER NOT NULL DEFAULT 0,
    achievements_json TEXT NOT NULL DEFAULT '[]',
    meta_json TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL,
    last_seen_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    device_label TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    last_seen_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);

CREATE TABLE IF NOT EXISTS point_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    delta INTEGER NOT NULL,
    balance_after INTEGER NOT NULL,
    source TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ledger_user ON point_ledger(user_id, id DESC);

CREATE TABLE IF NOT EXISTS kv_store (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS laws (
    id TEXT PRIMARY KEY,
    number INTEGER NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    author_id TEXT,
    author_tag TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    votes_for_json TEXT NOT NULL DEFAULT '[]',
    votes_against_json TEXT NOT NULL DEFAULT '[]',
    created_at REAL NOT NULL,
    ratified_at REAL
);

CREATE TABLE IF NOT EXISTS wallboard_mutations (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    user_tag TEXT NOT NULL,
    prompt TEXT NOT NULL,
    cost INTEGER NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    law_verdict TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_mutations_status ON wallboard_mutations(status, created_at DESC);

CREATE TABLE IF NOT EXISTS farms (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    gold INTEGER NOT NULL DEFAULT 150,
    level INTEGER NOT NULL DEFAULT 1,
    xp INTEGER NOT NULL DEFAULT 0,
    grid_size INTEGER NOT NULL DEFAULT 16,
    plots_json TEXT NOT NULL DEFAULT '[]',
    upgrades_json TEXT NOT NULL DEFAULT '{}',
    inventory_json TEXT NOT NULL DEFAULT '{}',
    stats_json TEXT NOT NULL DEFAULT '{}',
    last_tick_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS farm_orders (
    id TEXT PRIMARY KEY,
    crop_key TEXT NOT NULL,
    qty INTEGER NOT NULL,
    reward_gold INTEGER NOT NULL,
    reward_points INTEGER NOT NULL,
    expires_at REAL NOT NULL,
    claimed_by_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS vampires (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    blood INTEGER NOT NULL DEFAULT 250,
    vault_blood INTEGER NOT NULL DEFAULT 0,
    level INTEGER NOT NULL DEFAULT 1,
    xp INTEGER NOT NULL DEFAULT 0,
    skill_points INTEGER NOT NULL DEFAULT 3,
    hp INTEGER NOT NULL DEFAULT 100,
    max_hp INTEGER NOT NULL DEFAULT 100,
    energy INTEGER NOT NULL DEFAULT 25,
    max_energy INTEGER NOT NULL DEFAULT 25,
    rage INTEGER NOT NULL DEFAULT 5,
    max_rage INTEGER NOT NULL DEFAULT 5,
    atk INTEGER NOT NULL DEFAULT 10,
    defense INTEGER NOT NULL DEFAULT 10,
    minions_json TEXT NOT NULL DEFAULT '{}',
    abilities_json TEXT NOT NULL DEFAULT '{}',
    coven_ids_json TEXT NOT NULL DEFAULT '[]',
    wins INTEGER NOT NULL DEFAULT 0,
    losses INTEGER NOT NULL DEFAULT 0,
    last_regen_at REAL NOT NULL,
    last_income_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS vampire_hitlist (
    id TEXT PRIMARY KEY,
    target_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    target_tag TEXT NOT NULL,
    placer_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    placer_tag TEXT NOT NULL,
    bounty_blood INTEGER NOT NULL,
    bounty_points INTEGER NOT NULL DEFAULT 35,
    status TEXT NOT NULL DEFAULT 'open',
    claimed_by_id TEXT,
    claimed_by_tag TEXT,
    created_at REAL NOT NULL,
    claimed_at REAL
);

CREATE TABLE IF NOT EXISTS vampire_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    attacker_id TEXT NOT NULL,
    defender_id TEXT NOT NULL,
    summary TEXT NOT NULL,
    winner_id TEXT NOT NULL,
    blood_stolen INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS pets (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    species TEXT NOT NULL,
    stage INTEGER NOT NULL DEFAULT 1,
    variant TEXT NOT NULL DEFAULT 'normal',
    level INTEGER NOT NULL DEFAULT 1,
    xp INTEGER NOT NULL DEFAULT 0,
    hunger REAL NOT NULL DEFAULT 85,
    happiness REAL NOT NULL DEFAULT 85,
    energy REAL NOT NULL DEFAULT 90,
    hygiene REAL NOT NULL DEFAULT 90,
    hp INTEGER NOT NULL DEFAULT 80,
    max_hp INTEGER NOT NULL DEFAULT 80,
    atk INTEGER NOT NULL DEFAULT 14,
    defense INTEGER NOT NULL DEFAULT 10,
    spd INTEGER NOT NULL DEFAULT 12,
    coins INTEGER NOT NULL DEFAULT 60,
    hat TEXT NOT NULL DEFAULT '',
    owned_hats_json TEXT NOT NULL DEFAULT '[]',
    wins INTEGER NOT NULL DEFAULT 0,
    losses INTEGER NOT NULL DEFAULT 0,
    sleeping INTEGER NOT NULL DEFAULT 0,
    last_tick_at REAL NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS pet_battles (
    id TEXT PRIMARY KEY,
    challenger_id TEXT NOT NULL,
    defender_id TEXT NOT NULL,
    winner_id TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'pvp',
    log_json TEXT NOT NULL DEFAULT '[]',
    reward_points INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS siege_profiles (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    gold INTEGER NOT NULL DEFAULT 100,
    best_stage INTEGER NOT NULL DEFAULT 0,
    best_score INTEGER NOT NULL DEFAULT 0,
    max_army INTEGER NOT NULL DEFAULT 6,
    bosses_slain INTEGER NOT NULL DEFAULT 0,
    runs_played INTEGER NOT NULL DEFAULT 0,
    hero TEXT NOT NULL DEFAULT 'vanguard',
    owned_heroes_json TEXT NOT NULL DEFAULT '["vanguard"]',
    upgrades_json TEXT NOT NULL DEFAULT '{}',
    last_pts_at REAL NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL
);
"""


def init_db() -> None:
    with db_session() as conn:
        conn.executescript(SCHEMA_SQL)
        # Safe online migration for existing databases missing newer columns
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
        if "siege_score" not in cols:
            conn.execute("ALTER TABLE users ADD COLUMN siege_score INTEGER NOT NULL DEFAULT 0")


def kv_get(conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
    row = conn.execute("SELECT value_json FROM kv_store WHERE key = ?", (key,)).fetchone()
    if row is None:
        return default
    return json.loads(row["value_json"])


def kv_set(conn: sqlite3.Connection, key: str, value: Any) -> None:
    now = time.time()
    conn.execute(
        """INSERT INTO kv_store(key, value_json, updated_at) VALUES(?, ?, ?)
           ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at""",
        (key, json.dumps(value, ensure_ascii=False), now),
    )


def import_legacy_state_if_needed(legacy_path: str | Path) -> bool:
    """Import players, games, notes, history, and achievements from an old omacon-lan state.json."""
    p = Path(legacy_path)
    if not p.is_file():
        return False
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return False

    now = time.time()
    with db_session() as conn:
        existing_users = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        if existing_users > 0:
            return False

        for idx, pl in enumerate(raw.get("players", [])):
            tag = str(pl.get("tag", "")).strip()[:24]
            if not tag:
                continue
            uid = str(pl.get("id") or f"u_{idx}")
            emoji = str(pl.get("emoji") or "🦊")[:8]
            ach = pl.get("ach") or []
            meta = {"legacy_import": True, "s1": pl.get("s1", 0)}
            # Give legacy players starter points + small legacy honorarium
            starter = 100
            conn.execute(
                """INSERT OR IGNORE INTO users
                   (id, tag, emoji, color_idx, pin_hash, role, points, lifetime_points,
                    blob_best, td_score, beers, gummies, achievements_json, meta_json, created_at, last_seen_at)
                   VALUES (?, ?, ?, ?, '', 'player', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    uid, tag, emoji, idx % 12, starter, starter,
                    int(pl.get("pts", 0)), int(pl.get("td", 0)),
                    int(pl.get("beers", 0)), int(pl.get("gummies", 0)),
                    json.dumps(ach, ensure_ascii=False), json.dumps(meta),
                    now, now,
                ),
            )

        board_meta = kv_get(conn, "board_state")
        if board_meta is None:
            from app.board import default_board_state
            bs = default_board_state()
            if raw.get("theme") in {"neon-barn", "synthwave", "terminal"}:
                bs["theme"] = raw["theme"]
            if isinstance(raw.get("games"), list) and raw["games"]:
                bs["games"] = raw["games"][:24]
            if isinstance(raw.get("notes"), list):
                bs["notes"] = raw["notes"][:40]
            if isinstance(raw.get("history"), list):
                bs["history"] = raw["history"][-60:]
            if isinstance(raw.get("achievements"), list):
                bs["achievements"] = raw["achievements"][-40:]
            if raw.get("s1champ"):
                bs["s1champ"] = raw["s1champ"]
            kv_set(conn, "board_state", bs)
    return True
