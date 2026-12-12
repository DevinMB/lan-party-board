"""Laws of the Wallboard: living LAN constitution enforced on LLM prompts and voted on by players."""
import json
import math
import secrets
import time
from typing import Any

from fastapi import HTTPException

from app.board import push_event
from app.db import db_session
from app.economy import POINT_COSTS, InsufficientPointsError, spend_points
from app.ws_bridge import board_hub

DEFAULT_LAWS = [
    (
        1,
        "Keep the Board Readable",
        "No wallboard prompt may hide the Leaderboard, QR code, or Now Playing panel, or make text unreadable on the TV.",
    ),
    (
        2,
        "Earn Your Power",
        "Wallboard Points are earned through LAN matches, Blob Royale, Tower Defense, Night Farm, Vampire Wars, and Pet Battles.",
    ),
    (
        3,
        "The Host's Word Is Final",
        "The Host (Admin) or designated Lawmakers may decree or repeal Laws directly; any player may spend 500 pts to propose a Law for a LAN majority vote.",
    ),
    (
        4,
        "Preserve the OMACON LAN Header",
        'The "OMACON LAN" title and top header bar are immutable and may never be renamed, hidden, or restyled by any prompt.',
    ),
]


def seed_default_laws() -> None:
    now = time.time()
    with db_session() as conn:
        cnt = conn.execute("SELECT COUNT(*) AS c FROM laws").fetchone()["c"]
        if cnt > 0:
            return
        for num, title, body in DEFAULT_LAWS:
            conn.execute(
                """INSERT INTO laws(id, number, title, body, author_id, author_tag, status, created_at, ratified_at)
                   VALUES (?, ?, ?, ?, NULL, 'The Founders', 'active', ?, ?)""",
                (f"law_{secrets.token_hex(4)}", num, title, body, now, now),
            )


def _row_to_law(r: Any) -> dict[str, Any]:
    vf = json.loads(r["votes_for_json"] or "[]")
    va = json.loads(r["votes_against_json"] or "[]")
    return {
        "id": r["id"],
        "number": r["number"],
        "title": r["title"],
        "body": r["body"],
        "authorId": r["author_id"],
        "authorTag": r["author_tag"],
        "status": r["status"],
        "votesFor": vf,
        "votesAgainst": va,
        "createdAt": r["created_at"],
        "ratifiedAt": r["ratified_at"],
    }


def list_laws() -> dict[str, Any]:
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM laws WHERE status != 'repealed' ORDER BY status ASC, number ASC, created_at ASC").fetchall()
        all_laws = [_row_to_law(r) for r in rows]
        active = [x for x in all_laws if x["status"] == "active"]
        proposed = [x for x in all_laws if x["status"] == "proposed"]
        lawmakers = [
            {"id": r["id"], "tag": r["tag"], "emoji": r["emoji"], "role": r["role"]}
            for r in conn.execute("SELECT id, tag, emoji, role FROM users WHERE role IN ('lawmaker', 'admin')").fetchall()
        ]
    return {"active": active, "proposed": proposed, "lawmakers": lawmakers, "proposalCost": POINT_COSTS["law_proposal"]}


def laws_prompt_text() -> str:
    data = list_laws()
    if not data["active"]:
        return "No active Laws of the Wallboard."
    return "\n".join(f"Law #{l['number']} ({l['title']}): {l['body']}" for l in data["active"])


def decree_law(actor: dict[str, Any], title: str, body: str) -> dict[str, Any]:
    if actor["role"] not in ("admin", "lawmaker"):
        raise HTTPException(403, "Only the Keeper of Laws (lawmaker) or host admin can decree laws directly")
    t = " ".join(title.split())[:60]
    b = " ".join(body.split())[:260]
    if len(t) < 3 or len(b) < 6:
        raise HTTPException(400, "Law needs a title (3+ chars) and text (6+ chars)")
    now = time.time()
    with db_session() as conn:
        max_num = conn.execute("SELECT COALESCE(MAX(number), 0) AS m FROM laws").fetchone()["m"]
        lid = f"law_{secrets.token_hex(4)}"
        conn.execute(
            """INSERT INTO laws(id, number, title, body, author_id, author_tag, status, created_at, ratified_at)
               VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?)""",
            (lid, int(max_num) + 1, t, b, actor["id"], actor["tag"], now, now),
        )
        row = conn.execute("SELECT * FROM laws WHERE id = ?", (lid,)).fetchone()
        push_event(f"⚖️ New Law #{int(max_num)+1} decreed by {actor['tag']}: {t}", category="law", conn=conn)
    board_hub.notify_sync("state")
    return _row_to_law(row)


def propose_law(actor: dict[str, Any], title: str, body: str) -> dict[str, Any]:
    t = " ".join(title.split())[:60]
    b = " ".join(body.split())[:260]
    if len(t) < 3 or len(b) < 6:
        raise HTTPException(400, "Law proposal needs a title (3+ chars) and text (6+ chars)")
    cost = POINT_COSTS["law_proposal"]
    now = time.time()
    with db_session() as conn:
        try:
            spend_points(actor["id"], cost, "law", f"Proposed Law: {t}", conn=conn)
        except InsufficientPointsError as e:
            raise HTTPException(400, str(e))
        max_num = conn.execute("SELECT COALESCE(MAX(number), 0) AS m FROM laws").fetchone()["m"]
        lid = f"law_{secrets.token_hex(4)}"
        conn.execute(
            """INSERT INTO laws(id, number, title, body, author_id, author_tag, status, votes_for_json, created_at)
               VALUES (?, ?, ?, ?, ?, ?, 'proposed', ?, ?)""",
            (lid, int(max_num) + 1, t, b, actor["id"], actor["tag"], json.dumps([actor["id"]]), now),
        )
        row = conn.execute("SELECT * FROM laws WHERE id = ?", (lid,)).fetchone()
        push_event(f"📜 {actor['tag']} proposed a Law: \"{t}\" — vote now!", category="law", conn=conn)
    board_hub.notify_sync("state")
    return _row_to_law(row)


def vote_law(actor: dict[str, Any], law_id: str, support: bool) -> dict[str, Any]:
    now = time.time()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM laws WHERE id = ?", (law_id,)).fetchone()
        if row is None or row["status"] != "proposed":
            raise HTTPException(404, "Proposed law not found")
        vf: list[str] = json.loads(row["votes_for_json"] or "[]")
        va: list[str] = json.loads(row["votes_against_json"] or "[]")
        uid = actor["id"]
        vf = [x for x in vf if x != uid]
        va = [x for x in va if x != uid]
        if support:
            vf.append(uid)
        else:
            va.append(uid)

        player_count = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        needed = max(2, min(4, math.ceil(player_count / 2)))
        new_status = "proposed"
        ratified_at = None
        if len(vf) >= needed and len(vf) > len(va):
            new_status = "active"
            ratified_at = now
            push_event(f"⚖️ RATIFIED! Law #{row['number']}: {row['title']}", category="law", conn=conn)
        elif len(va) >= needed and len(va) > len(vf):
            new_status = "repealed"
            push_event(f"🗑 Law proposal rejected: {row['title']}", category="law", conn=conn)

        conn.execute(
            "UPDATE laws SET votes_for_json = ?, votes_against_json = ?, status = ?, ratified_at = COALESCE(?, ratified_at) WHERE id = ?",
            (json.dumps(vf), json.dumps(va), new_status, ratified_at, law_id),
        )
        updated = conn.execute("SELECT * FROM laws WHERE id = ?", (law_id,)).fetchone()
    board_hub.notify_sync("state")
    return _row_to_law(updated)


def repeal_law(actor: dict[str, Any], law_id: str) -> dict[str, Any]:
    if actor["role"] not in ("admin", "lawmaker"):
        raise HTTPException(403, "Only the Keeper of Laws or host admin can repeal a law")
    with db_session() as conn:
        row = conn.execute("SELECT * FROM laws WHERE id = ?", (law_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Law not found")
        conn.execute("UPDATE laws SET status = 'repealed' WHERE id = ?", (law_id,))
        push_event(f"⚖️ {actor['tag']} repealed Law #{row['number']}: {row['title']}", category="law", conn=conn)
    board_hub.notify_sync("state")
    return {"ok": True, "id": law_id}


def summary() -> dict[str, Any]:
    data = list_laws()
    return {
        "active": data["active"][:8],
        "proposedCount": len(data["proposed"]),
        "lawmakers": data["lawmakers"],
    }
