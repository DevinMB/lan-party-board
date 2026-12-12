"""Vampire Wars (Mafia Wars style RPG): Blood, Energy, Rage, Minions, Abilities, Covens, PvP & Hitlist."""
import json
import math
import random
import secrets
import time
from typing import Any

from fastapi import HTTPException

from app import game_mutators
from app.board import grant_achievement, push_event
from app.db import db_session
from app.economy import award_points, update_game_score
from app.ws_bridge import board_hub

ENERGY_REGEN_SECS = 60     # +1 Energy every 60s (LAN-friendly pace!)
RAGE_REGEN_SECS = 120      # +1 Rage every 2 min
HP_REGEN_SECS = 45         # +5 HP every 45s
INCOME_TICK_SECS = 300     # Minion Blood payout accrues continuously (display per hour)

MISSIONS: dict[str, dict[str, Any]] = {
    "alley_feed": {"name": "Back-Alley Feed", "icon": "🦇", "tier": 1, "minLv": 1, "energy": 3, "bloodMin": 55, "bloodMax": 95, "xp": 14, "pts": 1},
    "night_club": {"name": "Crash the Nightclub", "icon": "🍸", "tier": 1, "minLv": 1, "energy": 6, "bloodMin": 125, "bloodMax": 200, "xp": 28, "pts": 2},
    "blood_bank": {"name": "Raid the Blood Bank", "icon": "🏥", "tier": 2, "minLv": 2, "energy": 10, "bloodMin": 260, "bloodMax": 410, "xp": 52, "pts": 3},
    "hunter_ambush": {"name": "Ambush Vampire Hunters", "icon": "🗡️", "tier": 2, "minLv": 3, "energy": 14, "bloodMin": 430, "bloodMax": 660, "xp": 80, "pts": 4},
    "council_heist": {"name": "Infiltrate Elder Council", "icon": "🏰", "tier": 3, "minLv": 4, "energy": 20, "bloodMin": 760, "bloodMax": 1150, "xp": 130, "pts": 5},
    "blood_eclipse": {"name": "Ritual of the Eclipse", "icon": "🌑", "tier": 3, "minLv": 6, "energy": 28, "bloodMin": 1350, "bloodMax": 2050, "xp": 210, "pts": 6},
}

MINIONS: dict[str, dict[str, Any]] = {
    "jogger": {"name": "Park Jogger", "icon": "🏃", "baseCost": 120, "incomeHr": 140, "minLv": 1},
    "watchman": {"name": "Night Watchman", "icon": "🔦", "baseCost": 340, "incomeHr": 420, "minLv": 1},
    "nurse": {"name": "Blood Bank Nurse", "icon": "💉", "baseCost": 900, "incomeHr": 1150, "minLv": 2},
    "hacker": {"name": "Cyber Thrall", "icon": "💻", "baseCost": 2200, "incomeHr": 2850, "minLv": 3},
    "frat": {"name": "Midnight Frat House", "icon": "🏠", "baseCost": 5200, "incomeHr": 6900, "minLv": 4},
    "swat": {"name": "Rogue SWAT Squad", "icon": "🛡️", "baseCost": 12500, "incomeHr": 17000, "minLv": 5},
    "syndicate": {"name": "Shadow Syndicate", "icon": "👁️", "baseCost": 28000, "incomeHr": 40000, "minLv": 7},
}

ABILITIES: dict[str, dict[str, Any]] = {
    # Offensive
    "fangs": {"name": "Razor Fangs", "icon": "🦷", "cat": "off", "cost": 160, "atk": 8, "defense": 2, "minLv": 1},
    "claws": {"name": "Crimson Claws", "icon": "🩸", "cat": "off", "cost": 650, "atk": 20, "defense": 4, "minLv": 2},
    "bloodbolt": {"name": "Sanguine Lance", "icon": "⚡", "cat": "off", "cost": 2200, "atk": 46, "defense": 10, "minLv": 4},
    "abyss": {"name": "Abyssal Swarm", "icon": "🦇", "cat": "off", "cost": 6500, "atk": 95, "defense": 20, "minLv": 6},
    # Defensive
    "cloak": {"name": "Shadow Cloak", "icon": "🧥", "cat": "def", "cost": 180, "atk": 2, "defense": 9, "minLv": 1},
    "mist": {"name": "Blood Mist", "icon": "🌫️", "cat": "def", "cost": 720, "atk": 5, "defense": 22, "minLv": 2},
    "aegis": {"name": "Obsidian Aegis", "icon": "🛡️", "cat": "def", "cost": 2400, "atk": 12, "defense": 50, "minLv": 4},
    # Movement / Utility
    "stalk": {"name": "Night Stalk", "icon": "🐾", "cat": "mov", "cost": 220, "atk": 5, "defense": 5, "minLv": 1},
    "blink": {"name": "Bat Swarm Blink", "icon": "💨", "cat": "mov", "cost": 1100, "atk": 16, "defense": 16, "minLv": 3},
    "eclipse": {"name": "Astral Phase", "icon": "🌌", "cat": "mov", "cost": 4200, "atk": 42, "defense": 42, "minLv": 5},
}

NPC_RIVALS = [
    {"id": "npc_1", "tag": "Baron Nosferatu", "emoji": "🧛", "level": 1, "power": 28, "rewardBlood": 160, "xp": 24},
    {"id": "npc_2", "tag": "Countess Vex", "emoji": "🩸", "level": 3, "power": 72, "rewardBlood": 420, "xp": 55},
    {"id": "npc_3", "tag": "Lord Malakor", "emoji": "🦇", "level": 5, "power": 155, "rewardBlood": 980, "xp": 110},
    {"id": "npc_4", "tag": "The Blood Sovereign", "emoji": "👑", "level": 8, "power": 320, "rewardBlood": 2200, "xp": 210},
]


def _xp_needed(lv: int) -> int:
    return 80 * lv + 35 * lv * lv


def _minion_cost(key: str, owned: int, qty: int = 1) -> int:
    base = MINIONS[key]["baseCost"]
    total = 0.0
    for i in range(qty):
        total += base * (1.13 ** (owned + i))
    # Classic Vampire Wars bulk discount (buying 10 saves ~10%)
    if qty >= 10:
        total *= 0.90
    elif qty >= 5:
        total *= 0.95
    return round(total)


def _hourly_income(minions: dict[str, int]) -> int:
    return sum(MINIONS[k]["incomeHr"] * int(cnt) for k, cnt in minions.items() if k in MINIONS)


def _combat_power(v: dict[str, Any]) -> tuple[int, int]:
    """Compute effective (attack, defense) using stats + Coven size + best abilities."""
    coven_size = 1 + len(v["covenIds"])
    ab = v["abilities"]
    best_atk, best_def = 0, 0
    for cat in ("off", "def", "mov"):
        # Each coven member equips one ability per category (ranked strongest first)
        owned_items = []
        for k, tier in ab.items():
            if k in ABILITIES and ABILITIES[k]["cat"] == cat and tier > 0:
                mult = 1.0 + 0.35 * (tier - 1)  # Mastery I/II/III
                owned_items.append((round(ABILITIES[k]["atk"] * mult), round(ABILITIES[k]["defense"] * mult)))
        if owned_items:
            top_a = max(x[0] for x in owned_items)
            top_d = max(x[1] for x in owned_items)
            scale = 1.0 + 0.25 * min(coven_size - 1, 8)
            best_atk += round(top_a * scale)
            best_def += round(top_d * scale)
    return v["atk"] + best_atk, v["defense"] + best_def


def _load_or_create_vamp(conn: Any, user_id: str, now: float) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM vampires WHERE user_id = ?", (user_id,)).fetchone()
    if row is None:
        conn.execute(
            """INSERT INTO vampires
               (user_id, blood, vault_blood, level, xp, skill_points, hp, max_hp, energy, max_energy,
                rage, max_rage, atk, defense, minions_json, abilities_json, coven_ids_json,
                wins, losses, last_regen_at, last_income_at, updated_at)
               VALUES (?, 280, 0, 1, 0, 3, 100, 100, 25, 25, 5, 5, 10, 10, '{}', '{"fangs":1}', '[]', 0, 0, ?, ?, ?)""",
            (user_id, now, now, now),
        )
        row = conn.execute("SELECT * FROM vampires WHERE user_id = ?", (user_id,)).fetchone()

    v = {
        "userId": user_id,
        "blood": int(row["blood"]),
        "vaultBlood": int(row["vault_blood"]),
        "level": int(row["level"]),
        "xp": int(row["xp"]),
        "skillPoints": int(row["skill_points"]),
        "hp": int(row["hp"]),
        "maxHp": int(row["max_hp"]),
        "energy": int(row["energy"]),
        "maxEnergy": int(row["max_energy"]),
        "rage": int(row["rage"]),
        "maxRage": int(row["max_rage"]),
        "atk": int(row["atk"]),
        "defense": int(row["defense"]),
        "minions": json.loads(row["minions_json"] or "{}"),
        "abilities": json.loads(row["abilities_json"] or "{}"),
        "covenIds": json.loads(row["coven_ids_json"] or "[]"),
        "wins": int(row["wins"]),
        "losses": int(row["losses"]),
        "lastRegenAt": float(row["last_regen_at"]),
        "lastIncomeAt": float(row["last_income_at"]),
    }

    # Apply real-time resource regeneration (scaled by active Night Rules)
    nr_eff = game_mutators.get_effective("vampire", conn=conn)
    regen_mult = float(nr_eff.get("regenSpeedMult", 1.0))
    minion_mult = float(nr_eff.get("minionIncomeMult", 1.0))
    dt = max(0.0, now - v["lastRegenAt"])
    dt_eff = dt * regen_mult
    e_gain = int(dt_eff // ENERGY_REGEN_SECS)
    r_gain = int(dt_eff // RAGE_REGEN_SECS)
    h_gain = int(dt_eff // HP_REGEN_SECS) * 5
    if e_gain > 0 or r_gain > 0 or h_gain > 0:
        v["energy"] = min(v["maxEnergy"], v["energy"] + e_gain)
        v["rage"] = min(v["maxRage"], v["rage"] + r_gain)
        v["hp"] = min(v["maxHp"], v["hp"] + h_gain)
        v["lastRegenAt"] = now - ((dt_eff % min(ENERGY_REGEN_SECS, HP_REGEN_SECS)) / max(0.25, regen_mult))
        conn.execute(
            "UPDATE vampires SET energy=?, rage=?, hp=?, last_regen_at=?, updated_at=? WHERE user_id=?",
            (v["energy"], v["rage"], v["hp"], v["lastRegenAt"], now, user_id),
        )

    inc_hr = round(_hourly_income(v["minions"]) * minion_mult)
    elapsed_inc = min(max(0.0, now - v["lastIncomeAt"]), 12 * 3600)  # cap offline accrual at 12h
    v["pendingIncome"] = math.floor(inc_hr * (elapsed_inc / 3600.0))
    v["incomeHr"] = inc_hr
    eff_a, eff_d = _combat_power(v)
    v["effectiveAtk"] = eff_a
    v["effectiveDef"] = eff_d
    v["nextXp"] = _xp_needed(v["level"])
    return v


def _save_vamp(conn: Any, v: dict[str, Any], now: float) -> bool:
    leveled = False
    while v["xp"] >= _xp_needed(v["level"]):
        v["xp"] -= _xp_needed(v["level"])
        v["level"] += 1
        v["skillPoints"] += 4
        # Full refill on level up (classic Mafia/Vampire Wars dopamine!)
        v["energy"] = v["maxEnergy"]
        v["rage"] = v["maxRage"]
        v["hp"] = v["maxHp"]
        leveled = True
        award_points(v["userId"], 15, "vampire", f"Vampire Wars Level {v['level']}!", conn=conn)
        update_game_score(v["userId"], "vampire_score", 150, mode="add", conn=conn)

    conn.execute(
        """UPDATE vampires SET blood=?, vault_blood=?, level=?, xp=?, skill_points=?,
           hp=?, max_hp=?, energy=?, max_energy=?, rage=?, max_rage=?, atk=?, defense=?,
           minions_json=?, abilities_json=?, coven_ids_json=?, wins=?, losses=?,
           last_regen_at=?, last_income_at=?, updated_at=? WHERE user_id=?""",
        (
            v["blood"], v["vaultBlood"], v["level"], v["xp"], v["skillPoints"],
            v["hp"], v["maxHp"], v["energy"], v["maxEnergy"], v["rage"], v["maxRage"],
            v["atk"], v["defense"], json.dumps(v["minions"]), json.dumps(v["abilities"]),
            json.dumps(v["covenIds"]), v["wins"], v["losses"],
            v["lastRegenAt"], v["lastIncomeAt"], now, v["userId"],
        ),
    )
    return leveled


def get_vampire_state(user: dict[str, Any]) -> dict[str, Any]:
    now = time.time()
    with db_session() as conn:
        v = _load_or_create_vamp(conn, user["id"], now)
        rivals = []
        for r in conn.execute(
            """SELECT u.id, u.tag, u.emoji, v.level, v.blood, v.hp, v.max_hp, v.wins, v.losses
               FROM vampires v JOIN users u ON u.id = v.user_id
               WHERE u.id != ? ORDER BY v.level DESC, v.wins DESC LIMIT 20""",
            (user["id"],),
        ).fetchall():
            rivals.append({
                "id": r["id"], "tag": r["tag"], "emoji": r["emoji"], "level": r["level"],
                "unbankedBlood": r["blood"], "hp": r["hp"], "maxHp": r["max_hp"],
                "wins": r["wins"], "losses": r["losses"],
                "inCoven": r["id"] in v["covenIds"],
            })
        hitlist = [
            dict(r) for r in conn.execute(
                "SELECT * FROM vampire_hitlist WHERE status = 'open' ORDER BY bounty_blood DESC LIMIT 15"
            ).fetchall()
        ]
        logs = [
            dict(r) for r in conn.execute(
                "SELECT * FROM vampire_logs WHERE attacker_id = ? OR defender_id = ? ORDER BY id DESC LIMIT 15",
                (user["id"], user["id"]),
            ).fetchall()
        ]

    # Precompute next minion costs for UI
    minion_shop = {}
    for k, m in MINIONS.items():
        owned = int(v["minions"].get(k, 0))
        minion_shop[k] = {
            **m,
            "owned": owned,
            "cost1": _minion_cost(k, owned, 1),
            "cost5": _minion_cost(k, owned, 5),
            "cost10": _minion_cost(k, owned, 10),
        }

    return {
        "vampire": v,
        "missions": MISSIONS,
        "minions": minion_shop,
        "abilities": ABILITIES,
        "rivals": rivals,
        "npcs": NPC_RIVALS,
        "hitlist": hitlist,
        "logs": logs,
        "nightRules": game_mutators.get_game_state("vampire"),
        "now": now,
    }


def do_mission(user: dict[str, Any], mission_key: str) -> dict[str, Any]:
    if mission_key not in MISSIONS:
        raise HTTPException(400, "Unknown mission")
    m = MISSIONS[mission_key]
    now = time.time()
    with db_session() as conn:
        v = _load_or_create_vamp(conn, user["id"], now)
        if v["level"] < m["minLv"]:
            raise HTTPException(400, f"Requires Vampire Level {m['minLv']}")
        if v["energy"] < m["energy"]:
            raise HTTPException(400, f"Need {m['energy']} Energy (have {v['energy']})")
        v["energy"] -= m["energy"]
        nr_eff = game_mutators.get_effective("vampire", conn=conn)
        blood_gain = max(1, round(random.randint(m["bloodMin"], m["bloodMax"]) * float(nr_eff.get("missionBloodMult", 1.0))))
        xp_gain = max(1, round(m["xp"] * float(nr_eff.get("xpMult", 1.0))))
        v["blood"] += blood_gain
        v["xp"] += xp_gain
        leveled = _save_vamp(conn, v, now)
        award_points(user["id"], m["pts"], "vampire", f"Mission: {m['name']}", conn=conn)
        update_game_score(user["id"], "vampire_score", xp_gain, mode="add", conn=conn)
        if leveled:
            push_event(f"🧛 {user['tag']} reached Vampire Level {v['level']}!", category="vampire", conn=conn)
    board_hub.notify_sync("state")
    return {
        "result": {"blood": blood_gain, "xp": xp_gain, "points": m["pts"], "leveled": leveled, "mission": m["name"]},
        **get_vampire_state(user),
    }


def collect_income(user: dict[str, Any]) -> dict[str, Any]:
    now = time.time()
    with db_session() as conn:
        v = _load_or_create_vamp(conn, user["id"], now)
        gain = int(v["pendingIncome"])
        if gain <= 0:
            raise HTTPException(400, "No minion Blood ready to collect yet — buy minions first!")
        v["blood"] += gain
        v["lastIncomeAt"] = now
        _save_vamp(conn, v, now)
    return {"collected": gain, **get_vampire_state(user)}


def vault_action(user: dict[str, Any], action: str, amount: int) -> dict[str, Any]:
    amount = int(amount)
    if amount <= 0:
        raise HTTPException(400, "Amount must be positive")
    now = time.time()
    with db_session() as conn:
        v = _load_or_create_vamp(conn, user["id"], now)
        if action == "deposit":
            if v["blood"] < amount:
                raise HTTPException(400, "Not enough unbanked Blood")
            fee = math.floor(amount * 0.10)  # classic 10% vault protection fee
            v["blood"] -= amount
            v["vaultBlood"] += amount - fee
        elif action == "withdraw":
            if v["vaultBlood"] < amount:
                raise HTTPException(400, "Not enough Blood in your Vault")
            v["vaultBlood"] -= amount
            v["blood"] += amount
        else:
            raise HTTPException(400, "Action must be deposit or withdraw")
        _save_vamp(conn, v, now)
    return get_vampire_state(user)


def buy_minion(user: dict[str, Any], minion_key: str, qty: int = 1) -> dict[str, Any]:
    if minion_key not in MINIONS or qty not in (1, 5, 10):
        raise HTTPException(400, "Invalid minion or quantity")
    now = time.time()
    with db_session() as conn:
        v = _load_or_create_vamp(conn, user["id"], now)
        if v["level"] < MINIONS[minion_key]["minLv"]:
            raise HTTPException(400, f"Requires Level {MINIONS[minion_key]['minLv']}")
        owned = int(v["minions"].get(minion_key, 0))
        cost = _minion_cost(minion_key, owned, qty)
        if v["blood"] < cost:
            raise HTTPException(400, f"Need {cost:,} unbanked Blood")
        v["blood"] -= cost
        v["minions"][minion_key] = owned + qty
        _save_vamp(conn, v, now)
    return get_vampire_state(user)


def buy_ability(user: dict[str, Any], ability_key: str) -> dict[str, Any]:
    if ability_key not in ABILITIES:
        raise HTTPException(400, "Unknown ability")
    a = ABILITIES[ability_key]
    now = time.time()
    with db_session() as conn:
        v = _load_or_create_vamp(conn, user["id"], now)
        if v["level"] < a["minLv"]:
            raise HTTPException(400, f"Requires Level {a['minLv']}")
        cur_tier = int(v["abilities"].get(ability_key, 0))
        if cur_tier >= 3:
            raise HTTPException(400, "Already Mastered (Tier III)")
        cost = round(a["cost"] * (2.2 ** cur_tier))
        if v["blood"] < cost:
            raise HTTPException(400, f"Need {cost:,} unbanked Blood")
        v["blood"] -= cost
        v["abilities"][ability_key] = cur_tier + 1
        _save_vamp(conn, v, now)
    return get_vampire_state(user)


def spend_skill_point(user: dict[str, Any], stat: str) -> dict[str, Any]:
    now = time.time()
    # Just like classic Vampire Wars: Rage costs 2 skill points!
    cost = 2 if stat == "rage" else 1
    with db_session() as conn:
        v = _load_or_create_vamp(conn, user["id"], now)
        if v["skillPoints"] < cost:
            raise HTTPException(400, f"Need {cost} Skill Point(s)")
        if stat == "atk":
            v["atk"] += 3
        elif stat == "defense":
            v["defense"] += 3
        elif stat == "energy":
            v["maxEnergy"] += 5
            v["energy"] += 5
        elif stat == "hp":
            v["maxHp"] += 20
            v["hp"] += 20
        elif stat == "rage":
            v["maxRage"] += 1
            v["rage"] += 1
        else:
            raise HTTPException(400, "Unknown stat")
        v["skillPoints"] -= cost
        _save_vamp(conn, v, now)
    return get_vampire_state(user)


def heal_vampire(user: dict[str, Any]) -> dict[str, Any]:
    now = time.time()
    with db_session() as conn:
        v = _load_or_create_vamp(conn, user["id"], now)
        missing = v["maxHp"] - v["hp"]
        if missing <= 0:
            raise HTTPException(400, "Already at full health")
        cost = max(25, missing * 2)
        if v["blood"] < cost:
            raise HTTPException(400, f"Clinic heal costs {cost} Blood")
        v["blood"] -= cost
        v["hp"] = v["maxHp"]
        _save_vamp(conn, v, now)
    return get_vampire_state(user)


def recruit_coven(user: dict[str, Any], target_user_id: str) -> dict[str, Any]:
    if target_user_id == user["id"]:
        raise HTTPException(400, "You are already leader of your Coven")
    now = time.time()
    with db_session() as conn:
        target = conn.execute("SELECT id, tag FROM users WHERE id = ?", (target_user_id,)).fetchone()
        if target is None:
            raise HTTPException(404, "Player not found")
        v = _load_or_create_vamp(conn, user["id"], now)
        if target_user_id in v["covenIds"]:
            raise HTTPException(400, "Already in your Coven")
        v["covenIds"].append(target_user_id)
        _save_vamp(conn, v, now)
        # Mutual coven bond
        tv = _load_or_create_vamp(conn, target_user_id, now)
        if user["id"] not in tv["covenIds"]:
            tv["covenIds"].append(user["id"])
            _save_vamp(conn, tv, now)
        if len(v["covenIds"]) >= 3:
            grant_achievement(user["id"], "vamp_coven", "🦇 COVEN MASTER", conn=conn)
    return get_vampire_state(user)


def place_bounty(user: dict[str, Any], target_user_id: str, blood_amount: int) -> dict[str, Any]:
    if target_user_id == user["id"]:
        raise HTTPException(400, "You can't put a bounty on yourself")
    blood_amount = int(blood_amount)
    if blood_amount < 200:
        raise HTTPException(400, "Minimum Hitlist bounty is 200 Blood")
    now = time.time()
    with db_session() as conn:
        target = conn.execute("SELECT id, tag FROM users WHERE id = ?", (target_user_id,)).fetchone()
        if target is None:
            raise HTTPException(404, "Target not found")
        v = _load_or_create_vamp(conn, user["id"], now)
        if v["blood"] < blood_amount:
            raise HTTPException(400, "Not enough unbanked Blood")
        v["blood"] -= blood_amount
        _save_vamp(conn, v, now)
        hid = f"hit_{secrets.token_hex(4)}"
        conn.execute(
            """INSERT INTO vampire_hitlist(id, target_id, target_tag, placer_id, placer_tag, bounty_blood, bounty_points, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, 10, 'open', ?)""",
            (hid, target["id"], target["tag"], user["id"], user["tag"], blood_amount, now),
        )
        push_event(f"🎯 HITLIST: {user['tag']} placed {blood_amount:,} Blood on {target['tag']}!", category="vampire", conn=conn)
    board_hub.notify_sync("state")
    return get_vampire_state(user)


def fight(user: dict[str, Any], target_id: str) -> dict[str, Any]:
    """Spend 1 Rage to attack a LAN rival vampire or NPC boss."""
    if target_id == user["id"]:
        raise HTTPException(400, "You can't fight yourself")
    now = time.time()

    with db_session() as conn:
        v = _load_or_create_vamp(conn, user["id"], now)
        if v["rage"] < 1:
            raise HTTPException(400, "Out of Rage (regenerates every 2 min or on level up)")
        if v["hp"] < 15:
            raise HTTPException(400, "HP too low (<15) — heal at the Blood Clinic first")
        v["rage"] -= 1

        npc = next((n for n in NPC_RIVALS if n["id"] == target_id), None)
        if npc:
            atk_roll = v["effectiveAtk"] * random.uniform(0.85, 1.2)
            def_roll = npc["power"] * random.uniform(0.85, 1.15)
            won = atk_roll >= def_roll
            dmg_taken = random.randint(8, 18) if won else random.randint(18, 32)
            v["hp"] = max(1, v["hp"] - dmg_taken)
            blood_gain = npc["rewardBlood"] if won else 0
            pts_gain = 4 if won else 0
            if won:
                v["wins"] += 1
                v["blood"] += blood_gain
                v["xp"] += npc["xp"]
                award_points(user["id"], pts_gain, "vampire", f"Defeated {npc['tag']}", conn=conn)
                update_game_score(user["id"], "vampire_score", 60, mode="add", conn=conn)
            else:
                v["losses"] += 1
            summary_txt = f"{'VICTORY' if won else 'DEFEAT'} vs {npc['tag']}: took {dmg_taken} dmg" + (f", looted {blood_gain:,} Blood (+{pts_gain} pts)" if won else "")
            conn.execute(
                "INSERT INTO vampire_logs(attacker_id, defender_id, summary, winner_id, blood_stolen, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (user["id"], npc["id"], summary_txt, user["id"] if won else npc["id"], blood_gain, now),
            )
            _save_vamp(conn, v, now)
            return {"outcome": {"won": won, "summary": summary_txt, "blood": blood_gain, "points": pts_gain, "dmgTaken": dmg_taken}, **get_vampire_state(user)}

        # Real LAN PvP Vampire Fight!
        t_row = conn.execute("SELECT id, tag, emoji FROM users WHERE id = ?", (target_id,)).fetchone()
        if t_row is None:
            raise HTTPException(404, "Target vampire not found")
        tv = _load_or_create_vamp(conn, target_id, now)

        atk_roll = v["effectiveAtk"] * random.uniform(0.85, 1.22)
        def_roll = tv["effectiveDef"] * random.uniform(0.85, 1.22)
        won = atk_roll >= def_roll
        dmg_to_def = random.randint(14, 30) if won else random.randint(6, 14)
        dmg_to_atk = random.randint(6, 15) if won else random.randint(16, 30)
        v["hp"] = max(1, v["hp"] - dmg_to_atk)
        tv["hp"] = max(1, tv["hp"] - dmg_to_def)

        stolen = 0
        pts_gain = 0
        bounty_msg = ""
        if won:
            v["wins"] += 1
            tv["losses"] += 1
            stolen = min(tv["blood"], max(40, round(tv["blood"] * random.uniform(0.12, 0.22)))) if tv["blood"] > 0 else 0
            tv["blood"] -= stolen
            v["blood"] += stolen + 45
            v["xp"] += 35
            # Anti-farm: max 1 PvP PTS payout per rival every 15 minutes
            recent_win = conn.execute(
                """SELECT 1 FROM vampire_logs
                   WHERE attacker_id = ? AND defender_id = ? AND winner_id = ? AND created_at >= ? LIMIT 1""",
                (user["id"], target_id, user["id"], now - 900.0),
            ).fetchone()
            pts_gain = 0 if recent_win else 10
            if pts_gain > 0:
                award_points(user["id"], pts_gain, "vampire", f"Vampire PvP win vs {t_row['tag']}", conn=conn)
            update_game_score(user["id"], "vampire_score", 90, mode="add", conn=conn)

            # Check open Hitlist bounties!
            bounty = conn.execute(
                "SELECT * FROM vampire_hitlist WHERE target_id = ? AND status = 'open' ORDER BY bounty_blood DESC LIMIT 1",
                (target_id,),
            ).fetchone()
            if bounty:
                conn.execute(
                    "UPDATE vampire_hitlist SET status='claimed', claimed_by_id=?, claimed_by_tag=?, claimed_at=? WHERE id=?",
                    (user["id"], user["tag"], now, bounty["id"]),
                )
                v["blood"] += int(bounty["bounty_blood"])
                pts_gain += int(bounty["bounty_points"])
                award_points(user["id"], int(bounty["bounty_points"]), "vampire", f"Claimed Hitlist bounty on {t_row['tag']}!", conn=conn)
                bounty_msg = f" + CLAIMED {bounty['bounty_blood']:,} BLOOD BOUNTY!"
                push_event(f"🩸 BOUNTY CLAIMED! {user['tag']} hunted down {t_row['tag']} (+{bounty['bounty_points']} pts)!", category="vampire", conn=conn)
            else:
                push_event(f"🧛 {user['tag']} ambushed {t_row['tag']} and drained {stolen:,} Blood!", category="vampire", conn=conn)
            if v["wins"] >= 5:
                grant_achievement(user["id"], "vamp_5wins", "🩸 NIGHT STALKER", conn=conn)
        else:
            v["losses"] += 1
            tv["wins"] += 1
            tv["xp"] += 15

        summary_txt = (
            f"{user['tag']} {'defeated' if won else 'lost to'} {t_row['tag']}! "
            f"(ATK {round(atk_roll)} vs DEF {round(def_roll)})"
            + (f" Stole {stolen:,} Blood{bounty_msg}" if won else f" Took {dmg_to_atk} dmg")
        )
        conn.execute(
            "INSERT INTO vampire_logs(attacker_id, defender_id, summary, winner_id, blood_stolen, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (user["id"], target_id, summary_txt, user["id"] if won else target_id, stolen, now),
        )
        _save_vamp(conn, v, now)
        _save_vamp(conn, tv, now)

    board_hub.notify_sync("state")
    return {
        "outcome": {"won": won, "summary": summary_txt, "blood": stolen, "points": pts_gain, "dmgTaken": dmg_to_atk},
        **get_vampire_state(user),
    }


def summary() -> dict[str, Any]:
    with db_session() as conn:
        rows = conn.execute(
            """SELECT u.tag, u.emoji, v.level, v.wins, v.blood
               FROM vampires v JOIN users u ON u.id = v.user_id
               ORDER BY v.level DESC, v.wins DESC LIMIT 4"""
        ).fetchall()
        open_bounties = conn.execute("SELECT COUNT(*) AS c FROM vampire_hitlist WHERE status='open'").fetchone()["c"]
    return {
        "openBounties": int(open_bounties),
        "top": [[r["tag"], r["emoji"], r["level"], r["wins"]] for r in rows],
    }
