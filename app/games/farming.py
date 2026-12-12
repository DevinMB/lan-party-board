"""Night Farm: persistent real-time farming simulator that grows overnight across the LAN party."""
import json
import math
import random
import secrets
import time
from typing import Any

from fastapi import HTTPException

from app import game_mutators
from app.board import grant_achievement, push_event
from app.db import db_session, kv_get, kv_set
from app.economy import award_points, update_game_score
from app.ws_bridge import board_hub

# Crops span fast LAN breaks (45s–2m for Gold/XP), match-length (5–25m), and true overnight crops (1h–6h)!
CROPS: dict[str, dict[str, Any]] = {
    "radish": {"name": "Neon Radish", "icon": "🌱", "growSecs": 45, "seedCost": 10, "sellGold": 24, "xp": 8, "pts": 0, "unlockLv": 1, "tier": "fast"},
    "carrot": {"name": "LAN Carrot", "icon": "🥕", "growSecs": 120, "seedCost": 22, "sellGold": 55, "xp": 16, "pts": 0, "unlockLv": 1, "tier": "fast"},
    "corn": {"name": "Turbo Corn", "icon": "🌽", "growSecs": 300, "seedCost": 45, "sellGold": 120, "xp": 30, "pts": 1, "unlockLv": 1, "tier": "short"},
    "pepper": {"name": "Inferno Pepper", "icon": "🌶️", "growSecs": 600, "seedCost": 80, "sellGold": 220, "xp": 50, "pts": 2, "unlockLv": 2, "tier": "match"},
    "melon": {"name": "Cyber Melon", "icon": "🍉", "growSecs": 1500, "seedCost": 150, "sellGold": 440, "xp": 95, "pts": 4, "unlockLv": 2, "tier": "match"},
    "pumpkin": {"name": "Midnight Pumpkin", "icon": "🎃", "growSecs": 3600, "seedCost": 280, "sellGold": 860, "xp": 180, "pts": 7, "unlockLv": 3, "tier": "long"},
    "moonberry": {"name": "Moonberry", "icon": "🫐", "growSecs": 10800, "seedCost": 520, "sellGold": 1850, "xp": 360, "pts": 12, "unlockLv": 3, "tier": "overnight"},
    "truffle": {"name": "Starlight Truffle", "icon": "🍄", "growSecs": 21600, "seedCost": 950, "sellGold": 3800, "xp": 700, "pts": 18, "unlockLv": 4, "tier": "overnight"},
}

UPGRADES: dict[str, dict[str, Any]] = {
    "sprinkler": {"name": "Auto-Sprinkler", "icon": "💧", "desc": "All newly planted crops start watered (+25% growth speed)", "baseCost": 180, "maxLv": 3},
    "fertilizer": {"name": "Compost Lab", "icon": "🧪", "desc": "+12% golden mutant chance per level (2x gold + bonus pts)", "baseCost": 240, "maxLv": 3},
    "greenhouse": {"name": "Night Greenhouse", "icon": "🏡", "desc": "+15% faster growth across all plots per level", "baseCost": 320, "maxLv": 3},
    "expand": {"name": "Expand Acreage", "icon": "🚜", "desc": "Add +4 farm plots (up to 36 plots)", "baseCost": 260, "maxLv": 5},
}

WEATHERS = [
    {"key": "sunny", "name": "Clear Skies", "icon": "☀️", "speed": 1.0, "mutant": 0.0, "autoWater": False, "desc": "Normal growth & cozy vibes"},
    {"key": "rain", "name": "LAN Rainstorm", "icon": "🌧️", "speed": 1.25, "mutant": 0.03, "autoWater": True, "desc": "Auto-waters every plot! +25% growth speed"},
    {"key": "bloodmoon", "name": "Blood Moon", "icon": "🩸", "speed": 1.15, "mutant": 0.18, "autoWater": False, "desc": "+18% Golden/Mutant harvest chance!"},
    {"key": "festival", "name": "Harvest Glow", "icon": "✨", "speed": 1.35, "mutant": 0.08, "autoWater": False, "desc": "+35% growth speed & sparkling yields!"},
]
WEATHER_PERIOD_SECS = 1800  # rotates every 30 minutes


def current_weather(now: float | None = None) -> dict[str, Any]:
    now = now or time.time()
    eff = game_mutators.get_effective("farm")
    forced = str(eff.get("forcedWeather") or "").strip().lower()
    if forced:
        match = next((x for x in WEATHERS if x["key"] == forced), None)
        if match:
            return {**match, "startedAt": now, "endsAt": now + WEATHER_PERIOD_SECS, "forcedByRule": True}
    with db_session() as conn:
        w = kv_get(conn, "farm_weather")
        if not w or w.get("endsAt", 0) <= now:
            choice = random.choice(WEATHERS)
            w = {**choice, "startedAt": now, "endsAt": now + WEATHER_PERIOD_SECS}
            kv_set(conn, "farm_weather", w)
        return w


def _xp_for_level(lv: int) -> int:
    return 100 * lv * lv


def _default_plots(n: int) -> list[dict[str, Any]]:
    return [{"i": i, "crop": None, "plantedAt": 0.0, "progress": 0.0, "watered": False, "mutant": False} for i in range(n)]


def _ensure_orders(conn: Any, now: float) -> list[dict[str, Any]]:
    conn.execute("DELETE FROM farm_orders WHERE expires_at <= ?", (now,))
    rows = conn.execute("SELECT * FROM farm_orders ORDER BY expires_at ASC").fetchall()
    if len(rows) < 3:
        crop_keys = list(CROPS.keys())
        for _ in range(3 - len(rows)):
            ck = random.choice(crop_keys[:6])
            c = CROPS[ck]
            qty = random.randint(2, 5)
            oid = f"ord_{secrets.token_hex(4)}"
            reward_gold = round(c["sellGold"] * qty * 1.45)
            reward_pts = max(10, min(25, c["pts"] * qty + 8))
            conn.execute(
                "INSERT INTO farm_orders(id, crop_key, qty, reward_gold, reward_points, expires_at, claimed_by_json) VALUES (?, ?, ?, ?, ?, ?, '[]')",
                (oid, ck, qty, reward_gold, reward_pts, now + 7200),
            )
        rows = conn.execute("SELECT * FROM farm_orders ORDER BY expires_at ASC").fetchall()
    out = []
    for r in rows:
        c = CROPS[r["crop_key"]]
        out.append({
            "id": r["id"],
            "cropKey": r["crop_key"],
            "cropName": c["name"],
            "cropIcon": c["icon"],
            "qty": r["qty"],
            "rewardGold": r["reward_gold"],
            "rewardPoints": r["reward_points"],
            "expiresAt": r["expires_at"],
            "claimedBy": json.loads(r["claimed_by_json"] or "[]"),
        })
    return out


def _advance_plots(plots: list[dict[str, Any]], upgrades: dict[str, int], dt: float, weather: dict[str, Any]) -> bool:
    if dt <= 0:
        return False
    eff = game_mutators.get_effective("farm")
    gh_mult = (1.0 + 0.15 * upgrades.get("greenhouse", 0)) * float(eff.get("growthSpeedMult", 1.0))
    mut_bonus = float(eff.get("mutantBonus", 0.0))
    w_mult = float(weather.get("speed", 1.0))
    auto_water = bool(weather.get("autoWater")) or upgrades.get("sprinkler", 0) > 0
    changed = False
    for p in plots:
        if not p.get("crop"):
            continue
        if auto_water and not p.get("watered"):
            p["watered"] = True
            changed = True
        if p.get("progress", 0.0) >= 1.0:
            continue
        crop = CROPS.get(p["crop"])
        if not crop:
            continue
        water_mult = 1.25 if p.get("watered") else 1.0
        step = (dt * gh_mult * w_mult * water_mult) / crop["growSecs"]
        p["progress"] = min(1.0, float(p.get("progress", 0.0)) + step)
        if p["progress"] >= 1.0 and not p.get("rolledMutant"):
            p["rolledMutant"] = True
            mut_chance = 0.05 + 0.12 * upgrades.get("fertilizer", 0) + float(weather.get("mutant", 0.0)) + mut_bonus
            p["mutant"] = random.random() < mut_chance
        changed = True
    return changed


def _load_or_create_farm(conn: Any, user_id: str, now: float, weather: dict[str, Any]) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM farms WHERE user_id = ?", (user_id,)).fetchone()
    if row is None:
        plots = _default_plots(16)
        conn.execute(
            """INSERT INTO farms(user_id, gold, level, xp, grid_size, plots_json, upgrades_json, inventory_json, stats_json, last_tick_at, updated_at)
               VALUES (?, 160, 1, 0, 16, ?, '{}', '{}', '{"harvested":0,"mutants":0,"helped":0}', ?, ?)""",
            (user_id, json.dumps(plots), now, now),
        )
        row = conn.execute("SELECT * FROM farms WHERE user_id = ?", (user_id,)).fetchone()

    plots = json.loads(row["plots_json"] or "[]")
    upgrades = json.loads(row["upgrades_json"] or "{}")
    inv = json.loads(row["inventory_json"] or "{}")
    stats = json.loads(row["stats_json"] or "{}")
    dt = max(0.0, now - float(row["last_tick_at"]))
    if _advance_plots(plots, upgrades, dt, weather) or dt >= 5.0:
        conn.execute(
            "UPDATE farms SET plots_json = ?, last_tick_at = ?, updated_at = ? WHERE user_id = ?",
            (json.dumps(plots), now, now, user_id),
        )

    return {
        "userId": user_id,
        "gold": int(row["gold"]),
        "level": int(row["level"]),
        "xp": int(row["xp"]),
        "nextXp": _xp_for_level(int(row["level"])),
        "gridSize": int(row["grid_size"]),
        "plots": plots,
        "upgrades": upgrades,
        "inventory": inv,
        "stats": stats,
    }


def _save_farm(conn: Any, farm: dict[str, Any], now: float) -> None:
    while farm["xp"] >= _xp_for_level(farm["level"]):
        farm["xp"] -= _xp_for_level(farm["level"])
        farm["level"] += 1
        award_points(farm["userId"], 12, "farm", f"Night Farm Level {farm['level']}!", conn=conn)
    conn.execute(
        """UPDATE farms SET gold=?, level=?, xp=?, grid_size=?, plots_json=?, upgrades_json=?,
           inventory_json=?, stats_json=?, last_tick_at=?, updated_at=? WHERE user_id=?""",
        (
            farm["gold"], farm["level"], farm["xp"], farm["gridSize"],
            json.dumps(farm["plots"]), json.dumps(farm["upgrades"]),
            json.dumps(farm["inventory"]), json.dumps(farm["stats"]),
            now, now, farm["userId"],
        ),
    )


def get_farm_state(user: dict[str, Any]) -> dict[str, Any]:
    now = time.time()
    weather = current_weather(now)
    with db_session() as conn:
        farm = _load_or_create_farm(conn, user["id"], now, weather)
        orders = _ensure_orders(conn, now)
        neighbors = [
            {"id": r["id"], "tag": r["tag"], "emoji": r["emoji"], "level": r["level"], "farmScore": r["farm_score"]}
            for r in conn.execute(
                """SELECT u.id, u.tag, u.emoji, u.farm_score, f.level
                   FROM farms f JOIN users u ON u.id = f.user_id
                   WHERE u.id != ? ORDER BY u.farm_score DESC LIMIT 12""",
                (user["id"],),
            ).fetchall()
        ]
    return {
        "farm": farm,
        "weather": weather,
        "crops": CROPS,
        "upgrades": UPGRADES,
        "orders": orders,
        "neighbors": neighbors,
        "nightRules": game_mutators.get_game_state("farm"),
        "now": now,
    }


def plant_crop(user: dict[str, Any], plot_indices: list[int], crop_key: str) -> dict[str, Any]:
    if crop_key not in CROPS:
        raise HTTPException(400, "Unknown crop")
    crop = CROPS[crop_key]
    now = time.time()
    weather = current_weather(now)
    planted = 0
    with db_session() as conn:
        farm = _load_or_create_farm(conn, user["id"], now, weather)
        if farm["level"] < crop["unlockLv"]:
            raise HTTPException(400, f"Unlock {crop['name']} at Farm Level {crop['unlockLv']}")
        auto_water = bool(weather.get("autoWater")) or farm["upgrades"].get("sprinkler", 0) > 0
        for idx in plot_indices:
            if not (0 <= idx < len(farm["plots"])):
                continue
            p = farm["plots"][idx]
            if p.get("crop") is not None:
                continue
            if farm["gold"] < crop["seedCost"]:
                break
            farm["gold"] -= crop["seedCost"]
            farm["plots"][idx] = {
                "i": idx, "crop": crop_key, "plantedAt": now, "progress": 0.0,
                "watered": auto_water, "mutant": False, "rolledMutant": False,
            }
            planted += 1
        if planted == 0:
            raise HTTPException(400, "Not enough gold or no empty plot selected")
        _save_farm(conn, farm, now)
    return {"planted": planted, **get_farm_state(user)}


def water_plots(user: dict[str, Any], plot_indices: list[int] | None = None) -> dict[str, Any]:
    now = time.time()
    weather = current_weather(now)
    watered = 0
    with db_session() as conn:
        farm = _load_or_create_farm(conn, user["id"], now, weather)
        targets = plot_indices if plot_indices is not None else list(range(len(farm["plots"])))
        for idx in targets:
            if 0 <= idx < len(farm["plots"]):
                p = farm["plots"][idx]
                if p.get("crop") and not p.get("watered") and p.get("progress", 0.0) < 1.0:
                    p["watered"] = True
                    watered += 1
        _save_farm(conn, farm, now)
    return {"watered": watered, **get_farm_state(user)}


def harvest_plots(user: dict[str, Any], plot_indices: list[int] | None = None, sell_immediately: bool = True) -> dict[str, Any]:
    now = time.time()
    weather = current_weather(now)
    eff = game_mutators.get_effective("farm")
    sell_gold_mult = float(eff.get("sellGoldMult", 1.0))
    harvested = 0
    gold_earned = 0
    pts_earned = 0
    mutants = 0
    with db_session() as conn:
        farm = _load_or_create_farm(conn, user["id"], now, weather)
        targets = plot_indices if plot_indices is not None else list(range(len(farm["plots"])))
        for idx in targets:
            if not (0 <= idx < len(farm["plots"])):
                continue
            p = farm["plots"][idx]
            if not p.get("crop") or p.get("progress", 0.0) < 1.0:
                continue
            ck = p["crop"]
            c = CROPS[ck]
            is_mut = bool(p.get("mutant"))
            mult = 2 if is_mut else 1
            harvested += 1
            if is_mut:
                mutants += 1
            if sell_immediately:
                gold_earned += max(1, round(c["sellGold"] * mult * sell_gold_mult))
            else:
                farm["inventory"][ck] = farm["inventory"].get(ck, 0) + mult
            farm["xp"] += c["xp"] * mult
            pts_earned += c["pts"] + (10 if is_mut else 0)
            farm["plots"][idx] = {"i": idx, "crop": None, "plantedAt": 0.0, "progress": 0.0, "watered": False, "mutant": False}

        if harvested == 0:
            raise HTTPException(400, "No ripe crops to harvest yet")

        farm["gold"] += gold_earned
        farm["stats"]["harvested"] = farm["stats"].get("harvested", 0) + harvested
        farm["stats"]["mutants"] = farm["stats"].get("mutants", 0) + mutants
        _save_farm(conn, farm, now)

        update_game_score(user["id"], "farm_score", harvested * 10 + mutants * 50, mode="add", conn=conn)
        if pts_earned > 0:
            award_points(user["id"], pts_earned, "farm", f"Harvested {harvested} crop(s)" + (f" ({mutants} ✨ mutant!)" if mutants else ""), conn=conn)
        if farm["stats"]["harvested"] >= 10:
            grant_achievement(user["id"], "farm_10", "🌾 GREEN THUMB", conn=conn)
        if mutants > 0:
            grant_achievement(user["id"], "farm_mutant", "✨ GOLDEN HARVEST", conn=conn)
            push_event(f"✨ {user['tag']} harvested {mutants} Golden Mutant crop(s) on Night Farm!", category="farm", conn=conn)

    board_hub.notify_sync("state")
    return {
        "harvested": harvested, "goldEarned": gold_earned, "pointsEarned": pts_earned, "mutants": mutants,
        **get_farm_state(user),
    }


def fulfill_order(user: dict[str, Any], order_id: str) -> dict[str, Any]:
    now = time.time()
    weather = current_weather(now)
    with db_session() as conn:
        row = conn.execute("SELECT * FROM farm_orders WHERE id = ?", (order_id,)).fetchone()
        if row is None or row["expires_at"] <= now:
            raise HTTPException(404, "Night Market order expired")
        claimed = json.loads(row["claimed_by_json"] or "[]")
        if user["id"] in claimed:
            raise HTTPException(400, "You already fulfilled this order")
        farm = _load_or_create_farm(conn, user["id"], now, weather)
        ck = row["crop_key"]
        have = farm["inventory"].get(ck, 0)
        if have < row["qty"]:
            raise HTTPException(400, f"Need {row['qty']}× {CROPS[ck]['name']} in your Barn (harvest to Barn first!)")
        farm["inventory"][ck] = have - row["qty"]
        farm["gold"] += int(row["reward_gold"])
        farm["xp"] += 60
        claimed.append(user["id"])
        conn.execute("UPDATE farm_orders SET claimed_by_json = ? WHERE id = ?", (json.dumps(claimed), order_id))
        _save_farm(conn, farm, now)
        update_game_score(user["id"], "farm_score", 100, mode="add", conn=conn)
        award_points(user["id"], int(row["reward_points"]), "farm", f"Night Market Order ({CROPS[ck]['name']})", conn=conn)
        push_event(f"📦 {user['tag']} fulfilled a Night Market order (+{row['reward_points']} pts)!", category="farm", conn=conn)
    board_hub.notify_sync("state")
    return get_farm_state(user)


def buy_upgrade(user: dict[str, Any], upgrade_key: str) -> dict[str, Any]:
    if upgrade_key not in UPGRADES:
        raise HTTPException(400, "Unknown upgrade")
    u = UPGRADES[upgrade_key]
    now = time.time()
    weather = current_weather(now)
    with db_session() as conn:
        farm = _load_or_create_farm(conn, user["id"], now, weather)
        cur_lv = int(farm["upgrades"].get(upgrade_key, 0))
        if cur_lv >= u["maxLv"]:
            raise HTTPException(400, "Already at max level")
        cost = round(u["baseCost"] * (1.7 ** cur_lv))
        if farm["gold"] < cost:
            raise HTTPException(400, f"Need {cost} gold (you have {farm['gold']})")
        farm["gold"] -= cost
        farm["upgrades"][upgrade_key] = cur_lv + 1
        if upgrade_key == "expand":
            old_n = len(farm["plots"])
            for i in range(old_n, min(36, old_n + 4)):
                farm["plots"].append({"i": i, "crop": None, "plantedAt": 0.0, "progress": 0.0, "watered": False, "mutant": False})
            farm["gridSize"] = len(farm["plots"])
        _save_farm(conn, farm, now)
    return get_farm_state(user)


def water_neighbor(user: dict[str, Any], target_user_id: str) -> dict[str, Any]:
    if target_user_id == user["id"]:
        raise HTTPException(400, "Use Water All on your own farm")
    now = time.time()
    weather = current_weather(now)
    helped = 0
    with db_session() as conn:
        target_farm = _load_or_create_farm(conn, target_user_id, now, weather)
        for p in target_farm["plots"]:
            if p.get("crop") and not p.get("watered") and p.get("progress", 0.0) < 1.0:
                p["watered"] = True
                helped += 1
        if helped == 0:
            raise HTTPException(400, "Their crops are already watered or empty")
        _save_farm(conn, target_farm, now)
        my_farm = _load_or_create_farm(conn, user["id"], now, weather)
        my_farm["gold"] += 20
        my_farm["stats"]["helped"] = my_farm["stats"].get("helped", 0) + 1
        wf = my_farm["stats"].setdefault("wateredFriends", {})
        last_w = float(wf.get(target_user_id, 0.0))
        pts_awarded = 0
        if now - last_w >= 900.0:
            wf[target_user_id] = now
            pts_awarded = 2
            award_points(user["id"], pts_awarded, "farm", "Watered a friend's Night Farm", conn=conn)
        _save_farm(conn, my_farm, now)
    return {"helped": helped, "pointsEarned": pts_awarded, **get_farm_state(user)}


def summary() -> dict[str, Any]:
    now = time.time()
    weather = current_weather(now)
    with db_session() as conn:
        rows = conn.execute(
            """SELECT u.tag, u.emoji, u.farm_score, f.level, f.gold
               FROM farms f JOIN users u ON u.id = f.user_id
               ORDER BY u.farm_score DESC LIMIT 4"""
        ).fetchall()
    return {
        "weather": {"icon": weather["icon"], "name": weather["name"], "desc": weather["desc"]},
        "top": [[r["tag"], r["emoji"], r["farm_score"], r["level"]] for r in rows],
    }
