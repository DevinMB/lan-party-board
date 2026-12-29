"""Unique user accounts & cookie-backed session management."""
import hashlib
import hmac
import json
import os
import random
import secrets
import time
from typing import Any

from fastapi import Cookie, HTTPException, Request, Response

from app.config import settings
from app.db import db_session
from app.economy import STARTER_POINTS

SESSION_COOKIE = "omacon_sid"
SESSION_TTL_SECS = 30 * 24 * 3600  # 30 days (full LAN weekend + beyond)
TAG_MAX = 22
EMOJI_MAX = 8
PLAYER_EMOJIS = ["🦊", "🐸", "🦖", "🐙", "👾", "🤖", "🐺", "🦝", "🐻", "🦄", "🐲", "🦅", "🐗", "🦈"]
BEE_EMOJI = "🐝"
RESTRICTED_EMOJIS = [BEE_EMOJI]
COLORS = [
    "#00d8ff", "#ff2e63", "#ffb020", "#7dff6a", "#b06bff", "#ff7ad9",
    "#25e8b0", "#ff7a00", "#5b8cff", "#ffe14d", "#ff4d4d", "#9cff2e",
]


def _hash_pin(pin: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.scrypt(pin.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${dk.hex()}"


def _verify_pin(pin: str, stored: str) -> bool:
    if not stored or "$" not in stored:
        return False
    parts = stored.split("$")
    if len(parts) != 3 or parts[0] != "scrypt":
        return False
    salt = bytes.fromhex(parts[1])
    expected = bytes.fromhex(parts[2])
    actual = hashlib.scrypt(pin.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return hmac.compare_digest(actual, expected)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _new_id(prefix: str) -> str:
    return f"{prefix}{secrets.token_hex(6)}"


def clean_tag(tag: str) -> str:
    s = " ".join(str(tag or "").split())[:TAG_MAX]
    if len(s) < 2:
        raise HTTPException(400, "Gamer tag must be at least 2 characters")
    return s


def clean_pin(pin: str) -> str:
    s = str(pin or "").strip()
    if not 4 <= len(s) <= 32:
        raise HTTPException(400, "PIN / password must be 4–32 characters")
    return s


def user_public(row: Any) -> dict[str, Any]:
    d = dict(row)
    return {
        "id": d["id"],
        "tag": d["tag"],
        "emoji": d["emoji"],
        "colorIdx": d["color_idx"],
        "color": COLORS[d["color_idx"] % len(COLORS)],
        "role": d["role"],
        "points": d["points"],
        "lifetimePoints": d["lifetime_points"],
        "pts": d["blob_best"],
        "td": d["td_score"],
        "beers": d["beers"],
        "gummies": d["gummies"],
        "farm": d["farm_score"],
        "vampire": d["vampire_score"],
        "pet": d["pet_score"],
        "ach": json.loads(d.get("achievements_json") or "[]"),
        "claimed": bool(d.get("pin_hash")),
        "createdAt": d["created_at"],
        "lastSeenAt": d["last_seen_at"],
    }


def _create_session(conn: Any, user_id: str, device_label: str = "") -> str:
    token = secrets.token_urlsafe(32)
    now = time.time()
    conn.execute(
        "INSERT INTO sessions(token_hash, user_id, device_label, created_at, expires_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?)",
        (_hash_token(token), user_id, device_label[:80], now, now + SESSION_TTL_SECS, now),
    )
    return token


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=SESSION_TTL_SECS,
        httponly=True,
        samesite="lax",
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=SESSION_COOKIE, path="/")


def _validate_emoji_access(emoji: str, icon_password: str = "", current_emoji: str = "") -> None:
    """Enforce special password gate for restricted VIP player icons (🐝)."""
    if BEE_EMOJI in (emoji or ""):
        # Allow a user who already owns the Bee icon to keep it when editing other profile fields (e.g. color)
        if current_emoji and BEE_EMOJI in current_emoji and emoji == current_emoji:
            return
        expected = settings.bee_icon_password
        supplied = str(icon_password or "").strip()
        if not expected or not hmac.compare_digest(supplied, expected):
            raise HTTPException(403, "Special password required to use the 🐝 Bee icon")


def register_user(
    tag: str,
    pin: str,
    emoji: str = "",
    color_idx: int | None = None,
    admin_pin: str = "",
    icon_password: str = "",
    device_label: str = "",
) -> tuple[dict[str, Any], str]:
    tag_clean = clean_tag(tag)
    pin_clean = clean_pin(pin)
    emo = " ".join(str(emoji or "").split())[:EMOJI_MAX] or random.choice(PLAYER_EMOJIS)
    _validate_emoji_access(emo, icon_password=icon_password)
    cidx = int(color_idx) % len(COLORS) if isinstance(color_idx, int) else random.randrange(len(COLORS))
    now = time.time()

    with db_session() as conn:
        existing = conn.execute("SELECT * FROM users WHERE tag = ?", (tag_clean,)).fetchone()
        if existing is not None:
            if not existing["pin_hash"]:
                # Allow claiming an imported legacy player on first login!
                role = "admin" if (admin_pin and admin_pin == settings.admin_pin) else existing["role"]
                conn.execute(
                    "UPDATE users SET pin_hash = ?, emoji = ?, color_idx = ?, role = ?, last_seen_at = ? WHERE id = ?",
                    (_hash_pin(pin_clean), emo or existing["emoji"], cidx, role, now, existing["id"]),
                )
                token = _create_session(conn, existing["id"], device_label)
                row = conn.execute("SELECT * FROM users WHERE id = ?", (existing["id"],)).fetchone()
                return user_public(row), token
            raise HTTPException(409, "That gamer tag is already registered — log in with your PIN instead")

        user_count = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        role = "admin" if (user_count == 0 or (admin_pin and admin_pin == settings.admin_pin)) else "player"
        uid = _new_id("u")
        conn.execute(
            """INSERT INTO users
               (id, tag, emoji, color_idx, pin_hash, role, points, lifetime_points, created_at, last_seen_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (uid, tag_clean, emo, cidx, _hash_pin(pin_clean), role, STARTER_POINTS, STARTER_POINTS, now, now),
        )
        conn.execute(
            "INSERT INTO point_ledger(user_id, delta, balance_after, source, reason, created_at) VALUES (?, ?, ?, 'bonus', 'Welcome to OMACON LAN Hub!', ?)",
            (uid, STARTER_POINTS, STARTER_POINTS, now),
        )
        token = _create_session(conn, uid, device_label)
        row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        return user_public(row), token


def login_user(tag: str, pin: str, device_label: str = "") -> tuple[dict[str, Any], str]:
    tag_clean = clean_tag(tag)
    pin_clean = clean_pin(pin)
    now = time.time()

    with db_session() as conn:
        row = conn.execute("SELECT * FROM users WHERE tag = ?", (tag_clean,)).fetchone()
        if row is None:
            raise HTTPException(401, "Unknown gamer tag — register first")
        if not row["pin_hash"]:
            # Claim legacy unclaimed player with this PIN
            conn.execute("UPDATE users SET pin_hash = ?, last_seen_at = ? WHERE id = ?", (_hash_pin(pin_clean), now, row["id"]))
        elif not _verify_pin(pin_clean, row["pin_hash"]):
            raise HTTPException(401, "Wrong PIN for that gamer tag")
        else:
            conn.execute("UPDATE users SET last_seen_at = ? WHERE id = ?", (now, row["id"]))
        token = _create_session(conn, row["id"], device_label)
        updated = conn.execute("SELECT * FROM users WHERE id = ?", (row["id"],)).fetchone()
        return user_public(updated), token


def logout_token(token: str | None) -> None:
    if not token:
        return
    with db_session() as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash_token(token),))


def get_user_by_token(token: str | None) -> dict[str, Any] | None:
    if not token:
        return None
    now = time.time()
    th = _hash_token(token)
    with db_session() as conn:
        row = conn.execute(
            """SELECT u.*, s.expires_at FROM sessions s
               JOIN users u ON u.id = s.user_id
               WHERE s.token_hash = ?""",
            (th,),
        ).fetchone()
        if row is None:
            return None
        if row["expires_at"] < now:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (th,))
            return None
        conn.execute("UPDATE sessions SET last_seen_at = ? WHERE token_hash = ?", (now, th))
        conn.execute("UPDATE users SET last_seen_at = ? WHERE id = ?", (now, row["id"]))
        return user_public(row)


def get_user_by_id(user_id: str) -> dict[str, Any] | None:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return user_public(row) if row else None


def get_user_by_tag(tag: str) -> dict[str, Any] | None:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM users WHERE tag = ?", (tag.strip(),)).fetchone()
        return user_public(row) if row else None


def update_profile(
    user_id: str,
    emoji: str | None = None,
    color_idx: int | None = None,
    icon_password: str = "",
) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "User not found")
        new_emo = (" ".join(str(emoji).split())[:EMOJI_MAX] or row["emoji"]) if emoji is not None else row["emoji"]
        _validate_emoji_access(new_emo, icon_password=icon_password, current_emoji=row["emoji"])
        new_cidx = int(color_idx) % len(COLORS) if isinstance(color_idx, int) else row["color_idx"]
        conn.execute("UPDATE users SET emoji = ?, color_idx = ? WHERE id = ?", (new_emo, new_cidx, user_id))
        updated = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return user_public(updated)


def elevate_role(user_id: str, role: str) -> dict[str, Any]:
    if role not in {"player", "lawmaker", "admin"}:
        raise HTTPException(400, "Invalid role")
    with db_session() as conn:
        cur = conn.execute("SELECT role FROM users WHERE id = ?", (user_id,)).fetchone()
        if cur is None:
            raise HTTPException(404, "User not found")
        if cur["role"] == "admin" and role != "admin":
            admins = int(conn.execute("SELECT COUNT(*) AS c FROM users WHERE role = 'admin'").fetchone()["c"])
            if admins <= 1:
                raise HTTPException(400, "Cannot demote the last Host (Admin) account")
        conn.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return user_public(row)


def revoke_user_sessions(user_id: str) -> int:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        return int(cur.rowcount or 0)


def is_host_admin(user: dict[str, Any] | None) -> bool:
    if not user or user.get("role") != "admin":
        return False
    only_tag = settings.admin_only_tag
    if only_tag and user.get("tag", "").casefold() != only_tag.casefold():
        return False
    return True


def require_admin(omacon_sid: str | None = Cookie(default=None)) -> dict[str, Any]:
    u = get_user_by_token(omacon_sid)
    if not is_host_admin(u):
        raise HTTPException(403, "Host (Admin) access required")
    return u  # type: ignore[return-value]


def list_sessions_for_user(user_id: str) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT device_label, created_at, last_seen_at, expires_at FROM sessions WHERE user_id = ? ORDER BY last_seen_at DESC",
            (user_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def current_user_optional(omacon_sid: str | None = Cookie(default=None)) -> dict[str, Any] | None:
    return get_user_by_token(omacon_sid)


def current_user_required(omacon_sid: str | None = Cookie(default=None)) -> dict[str, Any]:
    u = get_user_by_token(omacon_sid)
    if u is None:
        raise HTTPException(401, "Sign in with your gamer tag & PIN to do that")
    return u


def device_label_from_request(request: Request) -> str:
    ua = request.headers.get("user-agent", "")
    ip = request.client.host if request.client else ""
    if "iPhone" in ua:
        dev = "iPhone"
    elif "Android" in ua:
        dev = "Android"
    elif "Windows" in ua:
        dev = "Windows PC"
    elif "Mac" in ua:
        dev = "Mac"
    elif "Linux" in ua:
        dev = "Linux"
    else:
        dev = "Browser"
    return f"{dev} ({ip})" if ip else dev
