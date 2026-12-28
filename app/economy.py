"""Unified LAN Points / Credits economy, anti-pump caps, and ledger."""
import sqlite3
import time
from typing import Any

from app.db import db_session

STARTER_POINTS = 25
HOURLY_MINIGAME_CAP = 120  # Rolling 60-minute max Wallboard PTS earned from mini-games per player
CAPPED_SOURCES = {"farm", "vampire", "pet", "blob", "td", "siege", "achievement"}

POINT_COSTS = {
    "llm_vibe": 75,         # Custom LLM prompt to mutate TV wallboard theme/effects/ticker
    "llm_overhaul": 150,    # Major LLM prompt with longer duration (30 min)
    "game_prompt": 100,     # Stack a persistent AI Night Rule onto a LAN game
    "game_purge": 60,       # Paid rollback: purge 1 stacked game rule or dispel an active TV vibe
    "game_reset": 125,      # Paid full rollback: wipe an entire game's rule stack back to Vanilla
    "shop_confetti": 25,    # Instant confetti + shoutout on TV
    "shop_spotlight": 40,   # Instant TV spotlight banner (5 min)
    "shop_theme": 35,       # Quick preset vibe hijack
    "law_proposal": 500,    # Propose a new Law of the Wallboard for LAN vote (expensive on purpose!)
}

EARNING_RULES = [
    {"game": "Main LAN Party", "icon": "🏆", "how": "Host-recorded main-game match win (+50 pts winner, +10 pts participants · bypasses hourly cap!)"},
    {"game": "Blob Arena", "icon": "🫧", "how": "Top 3 finish (+30 / +18 / +10 pts), Round Winner (+15 bonus), achievements (+20 pts)"},
    {"game": "Tower Defense", "icon": "🗼", "how": "Cleared waves & damage contribution (+2–40 pts per run)"},
    {"game": "Night Farm", "icon": "🌾", "how": "Match & overnight crops (+1–18 pts), Night Market orders (+10–25 pts), mutants (+10 pts), water friends (+2 pts / 15m)"},
    {"game": "Vampire Wars", "icon": "🧛", "how": "Missions (+1–6 pts), PvP wins (+10 pts / 15m per rival), Hitlist kills (+10 pts), Level up (+15 pts)"},
    {"game": "Pet Battle", "icon": "🥚", "how": "PvP duel wins (+12 pts), PvE arena wins (+3–10 pts / 3m), Pet evolution (+20 pts)"},
    {"game": "Gate Siege", "icon": "⚔️", "how": "First-clear stage bosses (+12–22 pts), repeat bridge runs (+3–8 pts / 2m), Armory & Hero progression"},
    {"game": "Hourly Pace Cap", "icon": "⚖️", "how": f"Mini-games award up to {HOURLY_MINIGAME_CAP} PTS per rolling hour (in-game Gold/Blood/XP stay unlimited!)"},
]

SCORE_COLUMNS = {"blob_best", "td_score", "farm_score", "vampire_score", "pet_score", "siege_score"}


class InsufficientPointsError(Exception):
    def __init__(self, needed: int, have: int):
        self.needed = needed
        self.have = have
        super().__init__(f"Need {needed} pts, but you only have {have} pts")


def _earned_last_hour(c: sqlite3.Connection, user_id: str, now: float) -> int:
    since = now - 3600.0
    placeholders = ",".join("?" for _ in CAPPED_SOURCES)
    row = c.execute(
        f"""SELECT COALESCE(SUM(delta), 0) AS s FROM point_ledger
            WHERE user_id = ? AND delta > 0 AND created_at >= ? AND source IN ({placeholders})""",
        (user_id, since, *CAPPED_SOURCES),
    ).fetchone()
    return int(row["s"]) if row else 0


def get_hourly_cap_status(user_id: str, conn: sqlite3.Connection | None = None) -> dict[str, int]:
    now = time.time()

    def _run(c: sqlite3.Connection) -> dict[str, int]:
        used = _earned_last_hour(c, user_id, now)
        return {"used": used, "cap": HOURLY_MINIGAME_CAP, "remaining": max(0, HOURLY_MINIGAME_CAP - used)}

    if conn is not None:
        return _run(conn)
    with db_session() as c:
        return _run(c)


def award_points(
    user_id: str,
    amount: int,
    source: str,
    reason: str,
    conn: sqlite3.Connection | None = None,
) -> int:
    """Credit points to a user and record a ledger entry.

    Mini-game sources are softly clamped to HOURLY_MINIGAME_CAP per rolling 60 minutes
    so players can't speed-pump TV prompts. Official Host LAN wins ('board') and
    Bend refunds ('llm_prompt') bypass the hourly cap.
    """
    amount = int(amount)
    if amount <= 0:
        return get_balance(user_id, conn=conn)

    def _run(c: sqlite3.Connection) -> int:
        row = c.execute("SELECT points FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            return 0
        now = time.time()
        credit = amount
        if source in CAPPED_SOURCES:
            used = _earned_last_hour(c, user_id, now)
            remaining = max(0, HOURLY_MINIGAME_CAP - used)
            credit = min(credit, remaining)
            if credit <= 0:
                return int(row["points"])

        new_bal = int(row["points"]) + credit
        c.execute(
            "UPDATE users SET points = points + ?, lifetime_points = lifetime_points + ?, last_seen_at = ? WHERE id = ?",
            (credit, credit, now, user_id),
        )
        c.execute(
            "INSERT INTO point_ledger(user_id, delta, balance_after, source, reason, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, credit, new_bal, source, reason[:140], now),
        )
        return new_bal

    if conn is not None:
        return _run(conn)
    with db_session() as c:
        return _run(c)


def spend_points(
    user_id: str,
    amount: int,
    source: str,
    reason: str,
    conn: sqlite3.Connection | None = None,
) -> int:
    """Atomically deduct points if balance is sufficient. Returns new balance."""
    amount = int(amount)
    if amount <= 0:
        return get_balance(user_id, conn=conn)

    def _run(c: sqlite3.Connection) -> int:
        row = c.execute("SELECT points FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            raise InsufficientPointsError(amount, 0)
        bal = int(row["points"])
        if bal < amount:
            raise InsufficientPointsError(amount, bal)
        new_bal = bal - amount
        now = time.time()
        c.execute("UPDATE users SET points = ?, last_seen_at = ? WHERE id = ?", (new_bal, now, user_id))
        c.execute(
            "INSERT INTO point_ledger(user_id, delta, balance_after, source, reason, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, -amount, new_bal, source, reason[:140], now),
        )
        return new_bal

    if conn is not None:
        return _run(conn)
    with db_session() as c:
        return _run(c)


def get_balance(user_id: str, conn: sqlite3.Connection | None = None) -> int:
    def _run(c: sqlite3.Connection) -> int:
        row = c.execute("SELECT points FROM users WHERE id = ?", (user_id,)).fetchone()
        return int(row["points"]) if row else 0

    if conn is not None:
        return _run(conn)
    with db_session() as c:
        return _run(c)


def update_game_score(
    user_id: str,
    column: str,
    value: int,
    mode: str = "add",
    conn: sqlite3.Connection | None = None,
) -> int:
    """Update a game-specific leaderboard score column ('add' or 'max')."""
    if column not in SCORE_COLUMNS:
        raise ValueError(f"Unknown score column: {column}")
    value = int(value)

    def _run(c: sqlite3.Connection) -> int:
        row = c.execute(f"SELECT {column} FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            return 0
        cur = int(row[column])
        nxt = max(cur, value) if mode == "max" else max(0, cur + value)
        if nxt != cur:
            c.execute(f"UPDATE users SET {column} = ? WHERE id = ?", (nxt, user_id))
        return nxt

    if conn is not None:
        return _run(conn)
    with db_session() as c:
        return _run(c)


def get_ledger(user_id: str, limit: int = 30) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT id, delta, balance_after, source, reason, created_at FROM point_ledger WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (user_id, min(limit, 100)),
        ).fetchall()
        return [dict(r) for r in rows]


def get_recent_global_ledger(limit: int = 15) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            """SELECT l.id, l.delta, l.source, l.reason, l.created_at, u.tag, u.emoji
               FROM point_ledger l JOIN users u ON u.id = l.user_id
               ORDER BY l.id DESC LIMIT ?""",
            (min(limit, 50),),
        ).fetchall()
        return [dict(r) for r in rows]
