"""Wallboard state, voting, layout, sticky notes, achievements, and unified snapshot."""
import copy
import json
import random
import secrets
import socket
import subprocess
import threading
import time
from collections import deque
from typing import Any

from app.auth import COLORS, user_public
from app.config import settings
from app.db import db_session, kv_get, kv_set
from app.economy import award_points, update_game_score
from app.ws_bridge import board_hub

NOTE_MAX, NAME_MAX, EMOJI_MAX = 160, 32, 8
THEMES = {"neon-barn", "synthwave", "terminal"}
SAFE_MAX = 8
LB_COLS = {"points": 16, "pts": 12, "td": 12, "beers": 10, "gummies": 10}
COL_MIN, COL_MAX, COL_STEP = 6, 34, 2
SORTS = {"points", "pts", "td", "farm", "vampire", "pet", "beers", "gummies"}
COUNTERS = {"beers": "beer 🍺", "gummies": "gummy 🍬"}

ACHIEVEMENTS = {
    "pts": {100: "🫧 FIRST BITE", 500: "⭐ BLOB STAR", 1000: "🏆 ARENA CHAMP", 2000: "🔥 UNSTOPPABLE"},
    "beers": {5: "🍻 FIVE BEERS", 10: "🛢 KEG LEGEND"},
    "gummies": {10: "🍭 SUGAR RUSH", 25: "🦷 SWEET TOOTH"},
}
ARENA_ACHIEVEMENTS = {
    "kill1": "🍴 FIRST KILL", "kill5": "🦈 FEEDING FRENZY", "slayer": "🗡 GIANT SLAYER",
    "mega": "🐋 MEGA BLOB", "winner": "👑 ARENA KING", "botfood": "🤡 BOT FOOD",
    "bounty": "🎯 BOUNTY HUNTER", "rampage": "💥 RAMPAGE",
    "victory": "👑 VICTORY ROYALE", "llama": "🦙 LLAMA DRAMA",
}
TD_ACHIEVEMENTS = {
    "boss": "👹 BOSS SLAYER", "max": "⭐ MAXED OUT", "kill100": "💯 CENTURY",
    "w10": "🛡 WAVE 10", "w20": "🏰 WAVE 20",
}
ARENA_ROUND_MAX = 10000

DEFAULT_LAYOUT = {
    "lb": {"x": 24, "y": 176, "w": 660, "h": 824, "s": 1},
    "np": {"x": 706, "y": 176, "w": 640, "h": 350, "s": 1},
    "vt": {"x": 706, "y": 546, "w": 640, "h": 454, "s": 1},
    "ag": {"x": 1368, "y": 176, "w": 528, "h": 440, "s": 1},
    "ac": {"x": 1368, "y": 636, "w": 528, "h": 364, "s": 1},
}
NOTE_COLORS = ["#ffe867", "#ff9ad5", "#8ff0ff", "#b6ff8a", "#ffc278"]


class BoardError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _new_id(prefix: str) -> str:
    return f"{prefix}{secrets.token_hex(5)}"


def _clean(v: Any, limit: int, required: bool = True) -> str:
    s = " ".join(str(v or "").split())[:limit]
    if required and not s:
        raise BoardError("empty text")
    return s


def _coord(v: Any, limit: int) -> int:
    if not isinstance(v, (int, float)):
        raise BoardError("bad position")
    return round(min(max(v, 0), limit))


def _fmt_secs(secs: float) -> str:
    h, m = divmod(int(secs) // 60, 60)
    return f"{h}h {m:02d}m" if h else f"{m}m {int(secs) % 60:02d}s"


def default_board_state() -> dict[str, Any]:
    return {
        "version": 1,
        "theme": "synthwave",
        "lbSort": "points",
        "safe": 2,
        "lbCols": dict(LB_COLS),
        "games": [
            {"id": "g1", "name": "CS2 / CS:GO", "emoji": "🔫"},
            {"id": "g2", "name": "Warcraft III", "emoji": "🧙"},
            {"id": "g3", "name": "Halo 2", "emoji": "🪖"},
            {"id": "g4", "name": "Rocket League", "emoji": "🚗"},
            {"id": "g5", "name": "Project Zomboid", "emoji": "🧟"},
            {"id": "g6", "name": "Mario Kart", "emoji": "🏁"},
        ],
        "nowPlaying": {"gameId": None, "timerStartedAt": None},
        "votes": {},  # user_id -> game_id
        "layout": copy.deepcopy(DEFAULT_LAYOUT),
        "notes": [],
        "achievements": [],
        "history": [],
        "lastEvent": None,
        "feed": [],  # live cross-game activity ticker for TV
    }


_lock = threading.RLock()
_undo_stack: deque[dict[str, Any]] = deque(maxlen=20)
_net_cache: dict[str, Any] = {"at": 0.0, "ip": None}
_summary_providers: dict[str, Any] = {}


def register_summary_provider(name: str, fn: Any) -> None:
    _summary_providers[name] = fn


def _load_board(conn: Any) -> dict[str, Any]:
    raw = kv_get(conn, "board_state")
    base = default_board_state()
    if isinstance(raw, dict):
        base.update(raw)
    if base.get("theme") not in THEMES:
        base["theme"] = "neon-barn"
    if base.get("lbSort") not in SORTS:
        base["lbSort"] = "points"
    for k, v in DEFAULT_LAYOUT.items():
        base["layout"][k] = {**v, **base.get("layout", {}).get(k, {})}
    return base


def _save_board(conn: Any, bs: dict[str, Any]) -> None:
    kv_set(conn, "board_state", bs)


def push_event(text: str, category: str = "board", conn: Any = None) -> None:
    """Record a TV toast + activity feed item and broadcast live."""
    now = time.time()

    def _run(c: Any) -> None:
        bs = _load_board(c)
        bs["version"] += 1
        ev = {"text": text[:200], "at": now, "v": bs["version"], "cat": category}
        bs["lastEvent"] = ev
        bs["feed"] = (bs.get("feed") or [])[-29:] + [ev]
        _save_board(c, bs)

    with _lock:
        if conn is not None:
            _run(conn)
        else:
            with db_session() as c:
                _run(c)
    board_hub.notify_sync("state", {"toast": text[:200]})


def grant_achievement(user_id: str, key: str, label: str, conn: Any = None, points: int = 20) -> bool:
    """Grant a unique achievement once per user (optional Wallboard PTS bonus)."""
    now = time.time()

    def _run(c: Any) -> bool:
        row = c.execute("SELECT id, tag, emoji, achievements_json FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            return False
        ach = json.loads(row["achievements_json"] or "[]")
        if key in ach:
            return False
        ach.append(key)
        c.execute("UPDATE users SET achievements_json = ? WHERE id = ?", (json.dumps(ach), user_id))
        if points > 0:
            award_points(user_id, points, "achievement", f"Unlocked {label}", conn=c)
        badge, name = label.split(" ", 1) if " " in label else ("🏅", label)
        bs = _load_board(c)
        bs["achievements"] = (bs.get("achievements") or [])[-39:] + [{
            "id": _new_id("a"), "playerId": row["id"], "tag": row["tag"], "emoji": row["emoji"],
            "badge": badge, "name": name, "at": now,
        }]
        bs["version"] += 1
        pts_suffix = f" (+{points} pts!)" if points > 0 else ""
        bs["lastEvent"] = {"text": f"🏅 {row['tag']} unlocked {label}{pts_suffix}", "at": now, "v": bs["version"], "cat": "ach"}
        bs["feed"] = (bs.get("feed") or [])[-29:] + [bs["lastEvent"]]
        _save_board(c, bs)
        return True

    with _lock:
        if conn is not None:
            ok = _run(conn)
        else:
            with db_session() as c:
                ok = _run(c)
    if ok:
        board_hub.notify_sync("state")
    return ok


def _find(items: list[dict[str, Any]], item_id: Any) -> dict[str, Any]:
    for it in items:
        if it.get("id") == item_id:
            return it
    raise BoardError("not found")


def _log_run(bs: dict[str, Any]) -> dict[str, Any] | None:
    np = bs["nowPlaying"]
    start = np.get("timerStartedAt")
    if not start or not np.get("gameId"):
        return None
    g = next((x for x in bs["games"] if x["id"] == np["gameId"]), None)
    secs = time.time() - start
    if not g or secs < 5:
        return None
    entry = {
        "id": _new_id("h"), "gameId": g["id"], "name": g["name"], "emoji": g["emoji"],
        "start": start, "end": time.time(), "secs": round(secs),
    }
    bs["history"] = (bs.get("history") or [])[-59:] + [entry]
    return entry


def do_board_action(action: dict[str, Any], actor: dict[str, Any]) -> dict[str, Any]:
    """Apply an authenticated wallboard action atomically."""
    t = action.get("type")
    now = time.time()

    with _lock:
        with db_session() as conn:
            bs = _load_board(conn)

            if t == "undo":
                if not _undo_stack:
                    raise BoardError("nothing to undo")
                v, votes, safe = bs["version"], bs["votes"], bs["safe"]
                bs = _undo_stack.pop()
                gids = {g["id"] for g in bs["games"]}
                bs["votes"] = {k: g for k, g in votes.items() if g in gids}
                bs["safe"] = safe
                bs["version"] = v + 1
                bs["lastEvent"] = {"text": f"↩ {actor['tag']} undid last board edit", "at": now, "v": bs["version"], "cat": "board"}
                _save_board(conn, bs)
            else:
                before = copy.deepcopy(bs)
                event: str | None = None

                if t == "adjust":
                    pid = action.get("playerId") or actor["id"]
                    field, delta = action.get("field"), action.get("delta")
                    if field not in COUNTERS or delta not in (1, -1):
                        raise BoardError("bad adjust")
                    if pid != actor["id"] and actor["role"] not in ("admin", "lawmaker"):
                        raise BoardError("You can only adjust your own counters", 403)
                    row = conn.execute(f"SELECT id, tag, {field} FROM users WHERE id = ?", (pid,)).fetchone()
                    if row is None:
                        raise BoardError("player not found")
                    old = int(row[field])
                    nxt = max(0, old + delta)
                    conn.execute(f"UPDATE users SET {field} = ? WHERE id = ?", (nxt, pid))
                    word, emo = COUNTERS[field].split(" ")
                    event = f"{row['tag']} {'+1' if delta > 0 else '-1'} {word}" + (f" {emo}" if delta > 0 else "")
                    for thresh, label in sorted(ACHIEVEMENTS.get(field, {}).items()):
                        if old < thresh <= nxt:
                            # Fun party counter badges award 0 Wallboard PTS so players can't spam-click +1 Beer for points!
                            grant_achievement(pid, f"{field}{thresh}", label, conn=conn, points=0)
                            bs = _load_board(conn)

                elif t == "recordMatchWin":
                    if actor["role"] not in ("admin", "lawmaker"):
                        raise BoardError("Only the Host (Admin) or Lawmakers can record official LAN match wins", 403)
                    winner_id = action.get("winnerId")
                    game_name = _clean(action.get("gameName") or "LAN Match", 40)
                    participant_ids = action.get("participantIds") or []
                    w_row = conn.execute("SELECT id, tag, emoji FROM users WHERE id = ?", (winner_id,)).fetchone()
                    if w_row is None:
                        raise BoardError("winner not found")
                    award_points(w_row["id"], 50, "board", f"Won {game_name}!", conn=conn)
                    for pid in participant_ids:
                        if pid and pid != w_row["id"]:
                            award_points(pid, 10, "board", f"Played {game_name}", conn=conn)
                    event = f"🏆 {w_row['emoji']} {w_row['tag']} won {game_name}! (+50 pts)"

                elif t == "addGame":
                    if len(bs["games"]) >= 24:
                        raise BoardError("too many games")
                    name = _clean(action.get("name"), NAME_MAX)
                    emoji = _clean(action.get("emoji"), EMOJI_MAX, False) or "🎮"
                    g = {"id": _new_id("g"), "name": name, "emoji": emoji}
                    bs["games"].append(g)
                    bs["votes"][actor["id"]] = g["id"]
                    event = f"{actor['tag']} suggested {emoji} {name}"

                elif t == "removeGame":
                    g = _find(bs["games"], action.get("gameId"))
                    if bs["nowPlaying"]["gameId"] == g["id"]:
                        _log_run(bs)
                        bs["nowPlaying"] = {"gameId": None, "timerStartedAt": None}
                        bs["ready"] = {}
                    bs["games"].remove(g)
                    bs["votes"] = {k: v for k, v in bs["votes"].items() if v != g["id"]}

                elif t == "setNowPlaying":
                    gid = action.get("gameId")
                    g = _find(bs["games"], gid) if gid is not None else None
                    if gid != bs["nowPlaying"]["gameId"]:
                        _log_run(bs)
                        bs["nowPlaying"] = {"gameId": gid, "timerStartedAt": None}
                        bs["ready"] = {}
                    event = f"Now playing: {g['emoji']} {g['name']}" if g else None

                elif t == "toggleReady":
                    ready = bs.setdefault("ready", {})
                    uid = actor["id"]
                    if ready.get(uid):
                        ready.pop(uid, None)
                        event = f"⏸ {actor['tag']} stepped out of ready-up"
                    else:
                        ready[uid] = {"tag": actor["tag"], "emoji": actor["emoji"], "at": now}
                        event = f"✅ {actor['emoji']} {actor['tag']} is READY!"

                elif t == "clearReady":
                    bs["ready"] = {}
                    event = f"🔄 {actor['tag']} reset the Ready-Up check"

                elif t == "vote":
                    gid = action.get("gameId")
                    uid = actor["id"]
                    if gid is None or bs["votes"].get(uid) == gid:
                        bs["votes"].pop(uid, None)
                    else:
                        _find(bs["games"], gid)
                        bs["votes"][uid] = gid

                elif t == "playWinner":
                    counts: dict[str, int] = {}
                    for gid in bs["votes"].values():
                        counts[gid] = counts.get(gid, 0) + 1
                    if not counts:
                        raise BoardError("no votes yet")
                    top = max(counts.values())
                    tied = [g for g in bs["games"] if counts.get(g["id"]) == top]
                    g = random.choice(tied)
                    _log_run(bs)
                    bs["nowPlaying"] = {"gameId": g["id"], "timerStartedAt": now}
                    bs["votes"] = {}
                    bs["ready"] = {}
                    how = f"{top} vote{'s' if top > 1 else ''}" + (f", {len(tied)}-way tiebreak" if len(tied) > 1 else "")
                    event = f"🗳 Vote winner: {g['emoji']} {g['name']} ({how})!"

                elif t == "startTimer":
                    if not bs["nowPlaying"]["gameId"]:
                        raise BoardError("pick a game first")
                    done = _log_run(bs)
                    bs["nowPlaying"]["timerStartedAt"] = now
                    event = f"⏱ {done['name']} logged at {_fmt_secs(done['secs'])}, restarted" if done else "⏱ Match timer started"

                elif t == "resetTimer":
                    done = _log_run(bs)
                    bs["nowPlaying"]["timerStartedAt"] = None
                    event = f"⏹ {done['emoji']} {done['name']}: played {_fmt_secs(done['secs'])}" if done else None

                elif t == "removeHistory":
                    h = _find(bs.setdefault("history", []), action.get("historyId"))
                    bs["history"].remove(h)

                elif t == "addNote":
                    if len(bs["notes"]) >= 40:
                        raise BoardError("wall is full, delete a note first")
                    bs["notes"].append({
                        "id": _new_id("n"),
                        "text": _clean(action.get("text"), NOTE_MAX, False),
                        "author": actor["tag"],
                        "x": _coord(action.get("x", 900), 1680),
                        "y": _coord(action.get("y", 480), 880),
                        "color": NOTE_COLORS[len(bs["notes"]) % len(NOTE_COLORS)],
                        "at": now,
                    })
                    event = f"📌 {actor['tag']} pinned a sticky note"

                elif t == "editNote":
                    _find(bs["notes"], action.get("noteId"))["text"] = _clean(action.get("text"), NOTE_MAX, False)

                elif t == "moveNote":
                    n = _find(bs["notes"], action.get("noteId"))
                    n["x"], n["y"] = _coord(action.get("x"), 1680), _coord(action.get("y"), 880)
                    bs["notes"].remove(n)
                    bs["notes"].append(n)

                elif t == "removeNote":
                    bs["notes"].remove(_find(bs["notes"], action.get("noteId")))

                elif t == "movePanel":
                    panel = action.get("panel")
                    if panel not in DEFAULT_LAYOUT:
                        raise BoardError("bad panel")
                    cur = bs["layout"][panel]
                    for k, limit in (("x", 1880), ("y", 1040), ("w", 1920), ("h", 1080)):
                        if k in action:
                            cur[k] = max(_coord(action[k], limit), 200) if k in "wh" else _coord(action[k], limit)
                    if "s" in action:
                        if not isinstance(action["s"], (int, float)):
                            raise BoardError("bad scale")
                        cur["s"] = round(min(max(action["s"], 0.5), 2.0), 2)

                elif t == "scaleAll":
                    delta = action.get("delta")
                    if delta not in (0.1, -0.1):
                        raise BoardError("bad delta")
                    for cur in bs["layout"].values():
                        cur["s"] = round(min(max(cur.get("s", 1) + delta, 0.5), 2.0), 2)

                elif t == "setSort":
                    if action.get("sort") not in SORTS:
                        raise BoardError("bad sort")
                    bs["lbSort"] = action["sort"]

                elif t == "setSafe":
                    delta = action.get("delta")
                    if delta not in (1, -1):
                        raise BoardError("bad delta")
                    bs["safe"] = min(max(bs.get("safe", 2) + delta, 0), SAFE_MAX)

                elif t == "setColWidth":
                    col, delta = action.get("col"), action.get("delta")
                    if col not in LB_COLS or delta not in (1, -1):
                        raise BoardError("bad column")
                    bs["lbCols"][col] = min(max(bs["lbCols"].get(col, LB_COLS[col]) + delta * COL_STEP, COL_MIN), COL_MAX)

                elif t == "setTheme":
                    if action.get("theme") not in THEMES:
                        raise BoardError("bad theme")
                    bs["theme"] = action["theme"]
                    event = f"🎨 {actor['tag']} switched theme to {action['theme']}"

                elif t == "resetLayout":
                    bs["layout"] = copy.deepcopy(DEFAULT_LAYOUT)
                    event = f"📐 {actor['tag']} reset wallboard layout"

                else:
                    raise BoardError(f"unknown action: {t}")

                if t not in ("vote", "setSafe"):
                    _undo_stack.append(before)
                bs["version"] += 1
                if event:
                    ev = {"text": event, "at": now, "v": bs["version"], "cat": "board"}
                    bs["lastEvent"] = ev
                    bs["feed"] = (bs.get("feed") or [])[-29:] + [ev]
                _save_board(conn, bs)

    board_hub.notify_sync("state")
    return snapshot()


# ---- Game callback bridges for Blob Royale & Tower Defense ----

def resolve_tag_in_db(name: str) -> str | None:
    with db_session() as conn:
        row = conn.execute("SELECT tag FROM users WHERE tag = ?", (str(name or "").strip(),)).fetchone()
        return row["tag"] if row else None


def on_arena_result(round_no: int, winner: list[Any] | None, earned: list[list[Any]], key: str | None = None) -> None:
    """Record Blob Royale round scores + award unified LAN Points!"""
    now = time.time()
    bits: list[str] = []
    with _lock:
        with db_session() as conn:
            for rank_idx, (name, raw_pts) in enumerate(earned):
                row = conn.execute("SELECT id, tag, blob_best, meta_json FROM users WHERE tag = ?", (name,)).fetchone()
                if row is None:
                    continue
                meta = json.loads(row["meta_json"] or "{}")
                run = meta.get("arenaRun") or {}
                pts = int(raw_pts)
                if run.get("key") == (key or round_no) and now - run.get("at", 0) < 600:
                    pts += int(run.get("pts", 0))
                pts = min(pts, ARENA_ROUND_MAX)
                meta["arenaRun"] = {"key": key or round_no, "pts": pts, "at": now}
                conn.execute("UPDATE users SET meta_json = ? WHERE id = ?", (json.dumps(meta), row["id"]))

                old = int(row["blob_best"])
                if pts > old:
                    update_game_score(row["id"], "blob_best", pts, mode="max", conn=conn)
                    bits.append(f"{row['tag']} new best {pts:,}")
                    for thresh, label in sorted(ACHIEVEMENTS["pts"].items()):
                        if old < thresh <= pts:
                            grant_achievement(row["id"], f"pts{thresh}", label, conn=conn)

                # Award unified LAN Credits at round end!
                if winner is not None:
                    placement_bonus = [30, 18, 10][rank_idx] if rank_idx < 3 else 4
                    if winner and not winner[1] and winner[0].casefold() == row["tag"].casefold():
                        placement_bonus += 15
                    award_points(row["id"], placement_bonus, "blob", f"Blob Arena R{round_no} (#{rank_idx + 1})", conn=conn)

            if winner and not winner[1]:
                w_row = conn.execute("SELECT id FROM users WHERE tag = ?", (winner[0],)).fetchone()
                if w_row:
                    grant_achievement(w_row["id"], "arena_winner", ARENA_ACHIEVEMENTS["winner"], conn=conn)

            if winner:
                text = f"🫧 Blob Arena R{round_no}: {'🤖 ' if winner[1] else ''}{winner[0]} wins"
                if bits:
                    text += " · " + ", ".join(bits[:2])
                push_event(text, category="blob", conn=conn)
            elif bits:
                push_event("🫧 " + ", ".join(bits[:3]), category="blob", conn=conn)
    board_hub.notify_sync("state")


def on_td_result(headline: str | None, earned: list[list[Any]]) -> None:
    """Record Tower Defense score + award unified LAN Points!"""
    with _lock:
        with db_session() as conn:
            for name, raw_pts in earned:
                pts = int(raw_pts)
                if pts <= 0:
                    continue
                row = conn.execute("SELECT id, tag FROM users WHERE tag = ?", (name,)).fetchone()
                if row is None:
                    continue
                update_game_score(row["id"], "td_score", pts, mode="add", conn=conn)
                # Convert TD score into LAN credits (paced for hourly cap)
                credits = max(2, min(40, pts // 4))
                award_points(row["id"], credits, "td", f"Tower Defense contribution (+{pts} TD)", conn=conn)
            if headline:
                push_event(headline, category="td", conn=conn)
    board_hub.notify_sync("state")


def make_feat_granter(prefix: str, table: dict[str, str]):
    def achieve(name: str, key: str) -> str | None:
        label = table.get(key)
        if not label:
            return None
        with db_session() as conn:
            row = conn.execute("SELECT id FROM users WHERE tag = ?", (name,)).fetchone()
            if row is None:
                return None
            ok = grant_achievement(row["id"], prefix + key, label, conn=conn)
            return label if ok else None
    return achieve


# ---- Network detection ----

def lan_ip() -> str | None:
    if time.time() - _net_cache["at"] < 15:
        return _net_cache["ip"]
    ip = None
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
    except OSError:
        pass
    if not ip or ip.startswith("127."):
        try:
            out = subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=2).stdout.split()
            ip = next((x for x in out if "." in x and not x.startswith("127.")), None)
        except Exception:
            pass
    _net_cache.update(at=time.time(), ip=ip)
    return ip


def snapshot() -> dict[str, Any]:
    """Build complete wallboard state snapshot for TV kiosk & editors."""
    with db_session() as conn:
        bs = _load_board(conn)
        rows = conn.execute("SELECT * FROM users ORDER BY points DESC, tag ASC").fetchall()
        players = [user_public(r) for r in rows]

    snap = copy.deepcopy(bs)
    snap.setdefault("ready", {})
    snap["players"] = players
    snap["server"] = {
        "ip": lan_ip(),
        "host": socket.gethostname() + ".local",
        "port": settings.port,
        "publicUrl": settings.public_url,
        "time": time.time(),
        "canUndo": len(_undo_stack) > 0,
        "llmProvider": settings.llm_provider,
        "llmModel": settings.llm_model,
    }
    for key, fn in _summary_providers.items():
        try:
            snap[key] = fn()
        except Exception:
            snap[key] = {}
    return snap
