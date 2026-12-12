"""Tamagotchi-style Pet Raising & Elemental Battle Arena."""
import json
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

SPECIES: dict[str, dict[str, Any]] = {
    "emberling": {"name": "Emberling", "icon": "🔥", "element": "fire", "color": "#ff6a2b", "special": "Pyro Burst", "hp": 84, "atk": 16, "def": 10, "spd": 13, "stages": ["Ember Egg", "Emberling", "Blazefox", "Solaris Drake"]},
    "aquafin": {"name": "Aquafin", "icon": "💧", "element": "water", "color": "#00d8ff", "special": "Tidal Wave", "hp": 92, "atk": 13, "def": 13, "spd": 12, "stages": ["Bubble Egg", "Aquafin", "Riptide Seal", "Abyssal Leviathan"]},
    "mosskit": {"name": "Mosskit", "icon": "🌿", "element": "nature", "color": "#5ad25a", "special": "Thorn Barrage", "hp": 96, "atk": 13, "def": 14, "spd": 10, "stages": ["Acorn Egg", "Mosskit", "Briar Lynx", "Elder Worldstag"]},
    "voltpup": {"name": "Voltpup", "icon": "⚡", "element": "electric", "color": "#ffe14d", "special": "Volt Fang", "hp": 78, "atk": 16, "def": 9, "spd": 17, "stages": ["Static Egg", "Voltpup", "Sparkhound", "Tempest Raiju"]},
    "umbracat": {"name": "Umbracat", "icon": "🌙", "element": "shadow", "color": "#c05cff", "special": "Nightmare Claw", "hp": 80, "atk": 17, "def": 10, "spd": 15, "stages": ["Eclipse Egg", "Umbracat", "Phantom Mew", "Void Sovereign"]},
    "mechabit": {"name": "Mechabit", "icon": "🤖", "element": "metal", "color": "#8ff0ff", "special": "Laser Overclock", "hp": 90, "atk": 14, "def": 16, "spd": 11, "stages": ["Core Pod", "Mechabit", "Cyber Bunny", "Omega Titan"]},
}

# Elemental advantage (+25% damage)
ELEMENT_STRONG = {
    "fire": {"nature", "metal"},
    "water": {"fire"},
    "nature": {"water", "electric"},
    "electric": {"water", "metal"},
    "shadow": {"electric", "nature"},
    "metal": {"shadow"},
}

HATS: dict[str, dict[str, Any]] = {
    "crown": {"name": "Pixel Crown", "icon": "👑", "cost": 80, "bonus": "+2 ATK"},
    "wizard": {"name": "Wizard Hat", "icon": "🧙", "cost": 65, "bonus": "+2 SPD"},
    "shades": {"name": "Deal-With-It Shades", "icon": "🕶️", "cost": 50, "bonus": "+2 DEF"},
    "cowboy": {"name": "LAN Cowboy", "icon": "🤠", "cost": 55, "bonus": "+6 HP"},
    "halo": {"name": "Radiant Halo", "icon": "😇", "cost": 95, "bonus": "+2 ALL"},
    "horns": {"name": "Gremlin Horns", "icon": "😈", "cost": 70, "bonus": "+3 ATK"},
}

PVE_CHALLENGERS = [
    {"id": "pve_1", "name": "Dust Bunny", "species": "mosskit", "level": 1, "stage": 1, "hp": 70, "atk": 12, "def": 8, "spd": 10, "coins": 30, "xp": 28, "pts": 3},
    {"id": "pve_2", "name": "Static Gremlin", "species": "voltpup", "level": 3, "stage": 2, "hp": 105, "atk": 18, "def": 12, "spd": 16, "coins": 55, "xp": 52, "pts": 5},
    {"id": "pve_3", "name": "Mecha Chomper", "species": "mechabit", "level": 5, "stage": 3, "hp": 145, "atk": 24, "def": 18, "spd": 15, "coins": 90, "xp": 90, "pts": 7},
    {"id": "pve_4", "name": "Apex Voidlord", "species": "umbracat", "level": 8, "stage": 4, "hp": 210, "atk": 34, "def": 24, "spd": 22, "coins": 160, "xp": 150, "pts": 10},
]

# Track per-user care XP cooldown (60s) so Feed/Clean can't be click-spammed for instant evolution
_CARE_XP_COOLDOWN: dict[tuple[str, str], float] = {}


def _xp_for_level(lv: int) -> int:
    return 45 * lv + 20 * lv * lv


def _stage_for_level(lv: int) -> int:
    if lv >= 7:
        return 4
    if lv >= 4:
        return 3
    if lv >= 2:
        return 2
    return 1


def _row_to_pet(row: Any, now: float, eff: dict[str, Any] | None = None) -> dict[str, Any]:
    nr = eff if eff is not None else game_mutators.get_effective_fast("pets")
    decay_m = float(nr.get("careDecayMult", 1.0))
    sleep_m = float(nr.get("sleepRegenMult", 1.0))
    dt_hr = min(max(0.0, (now - float(row["last_tick_at"])) / 3600.0), 18.0)
    sleeping = bool(row["sleeping"])
    hunger = max(5.0, float(row["hunger"]) - dt_hr * (3.5 if sleeping else 6.5) * decay_m)
    happiness = max(5.0, float(row["happiness"]) - dt_hr * (2.0 if sleeping else 5.5) * decay_m)
    hygiene = max(5.0, float(row["hygiene"]) - dt_hr * 4.5 * decay_m)
    energy = min(100.0, float(row["energy"]) + dt_hr * 48.0 * sleep_m) if sleeping else max(5.0, float(row["energy"]) - dt_hr * 4.0 * decay_m)

    # Care quality determines Radiant vs Normal vs Feral Gremlin aura!
    avg_care = (hunger + happiness + hygiene) / 3.0
    variant = "radiant" if avg_care >= 80 else "gremlin" if avg_care < 35 else "normal"
    sp = SPECIES.get(row["species"], SPECIES["emberling"])
    stage = int(row["stage"])

    return {
        "userId": row["user_id"],
        "name": row["name"],
        "species": row["species"],
        "speciesName": sp["name"],
        "icon": sp["icon"],
        "element": sp["element"],
        "color": sp["color"],
        "special": sp["special"],
        "stage": stage,
        "stageName": sp["stages"][min(stage - 1, 3)],
        "variant": variant,
        "level": int(row["level"]),
        "xp": int(row["xp"]),
        "nextXp": _xp_for_level(int(row["level"])),
        "hunger": round(hunger, 1),
        "happiness": round(happiness, 1),
        "energy": round(energy, 1),
        "hygiene": round(hygiene, 1),
        "hp": int(row["hp"]),
        "maxHp": int(row["max_hp"]),
        "atk": int(row["atk"]),
        "defense": int(row["defense"]),
        "spd": int(row["spd"]),
        "coins": int(row["coins"]),
        "hat": row["hat"] or "",
        "ownedHats": json.loads(row["owned_hats_json"] or "[]"),
        "wins": int(row["wins"]),
        "losses": int(row["losses"]),
        "sleeping": sleeping,
    }


def _effective_stats(pet: dict[str, Any]) -> dict[str, int]:
    atk, defense, spd, max_hp = pet["atk"], pet["defense"], pet["spd"], pet["maxHp"]
    # Care aura bonus
    if pet["variant"] == "radiant":
        atk += 3
        defense += 3
        spd += 2
    elif pet["variant"] == "gremlin":
        atk += 4  # feral glass-cannon!
        defense = max(4, defense - 3)
    hat = pet.get("hat")
    if hat == "crown":
        atk += 2
    elif hat == "wizard":
        spd += 2
    elif hat == "shades":
        defense += 2
    elif hat == "cowboy":
        max_hp += 6
    elif hat == "halo":
        atk += 2; defense += 2; spd += 2
    elif hat == "horns":
        atk += 3
    return {"hp": max_hp, "atk": atk, "def": defense, "spd": spd}


def _save_pet(conn: Any, pet: dict[str, Any], now: float, user_tag: str = "") -> bool:
    evolved = False
    while pet["xp"] >= _xp_for_level(pet["level"]):
        pet["xp"] -= _xp_for_level(pet["level"])
        pet["level"] += 1
        pet["maxHp"] += 10
        pet["hp"] = pet["maxHp"]
        pet["atk"] += 3
        pet["defense"] += 2
        pet["spd"] += 2
        new_stage = _stage_for_level(pet["level"])
        if new_stage > pet["stage"]:
            pet["stage"] = new_stage
            evolved = True
            award_points(pet["userId"], 20, "pet", f"{pet['name']} evolved to Stage {new_stage}!", conn=conn)
            update_game_score(pet["userId"], "pet_score", 120, mode="add", conn=conn)
            sp = SPECIES[pet["species"]]
            if user_tag:
                push_event(f"✨ EVOLUTION! {user_tag}'s {pet['name']} became {sp['stages'][new_stage-1]}! (+30 pts)", category="pet", conn=conn)
            if new_stage == 4:
                grant_achievement(pet["userId"], "pet_apex", "🐉 APEX TAMER", conn=conn)

    conn.execute(
        """UPDATE pets SET name=?, stage=?, variant=?, level=?, xp=?, hunger=?, happiness=?,
           energy=?, hygiene=?, hp=?, max_hp=?, atk=?, defense=?, spd=?, coins=?, hat=?,
           owned_hats_json=?, wins=?, losses=?, sleeping=?, last_tick_at=?, updated_at=? WHERE user_id=?""",
        (
            pet["name"], pet["stage"], pet["variant"], pet["level"], pet["xp"],
            pet["hunger"], pet["happiness"], pet["energy"], pet["hygiene"],
            pet["hp"], pet["maxHp"], pet["atk"], pet["defense"], pet["spd"],
            pet["coins"], pet["hat"], json.dumps(pet["ownedHats"]),
            pet["wins"], pet["losses"], int(pet["sleeping"]), now, now, pet["userId"],
        ),
    )
    return evolved


def get_pet_state(user: dict[str, Any]) -> dict[str, Any]:
    now = time.time()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM pets WHERE user_id = ?", (user["id"],)).fetchone()
        pet = _row_to_pet(row, now) if row else None
        if pet:
            conn.execute(
                "UPDATE pets SET hunger=?, happiness=?, energy=?, hygiene=?, variant=?, last_tick_at=? WHERE user_id=?",
                (pet["hunger"], pet["happiness"], pet["energy"], pet["hygiene"], pet["variant"], now, user["id"]),
            )
            pet["effective"] = _effective_stats(pet)

        rivals = []
        for r in conn.execute(
            """SELECT p.*, u.tag, u.emoji FROM pets p JOIN users u ON u.id = p.user_id
               WHERE p.user_id != ? ORDER BY p.wins DESC, p.level DESC LIMIT 20""",
            (user["id"],),
        ).fetchall():
            rp = _row_to_pet(r, now)
            rivals.append({
                "userId": r["user_id"], "ownerTag": r["tag"], "ownerEmoji": r["emoji"],
                "name": rp["name"], "species": rp["species"], "icon": rp["icon"],
                "element": rp["element"], "stage": rp["stage"], "stageName": rp["stageName"],
                "level": rp["level"], "variant": rp["variant"], "hat": rp["hat"],
                "wins": rp["wins"], "losses": rp["losses"],
            })

        battles = [
            {
                "id": r["id"], "mode": r["mode"], "winnerId": r["winner_id"],
                "rewardPoints": r["reward_points"], "log": json.loads(r["log_json"] or "[]"),
                "createdAt": r["created_at"],
            }
            for r in conn.execute(
                "SELECT * FROM pet_battles WHERE challenger_id = ? OR defender_id = ? ORDER BY created_at DESC LIMIT 10",
                (user["id"], user["id"]),
            ).fetchall()
        ]

    return {
        "pet": pet,
        "species": SPECIES,
        "hats": HATS,
        "rivals": rivals,
        "pve": PVE_CHALLENGERS,
        "battles": battles,
        "nightRules": game_mutators.get_game_state("pets"),
    }


def adopt_pet(user: dict[str, Any], name: str, species: str) -> dict[str, Any]:
    if species not in SPECIES:
        raise HTTPException(400, "Unknown pet species")
    clean_name = " ".join(str(name or "").split())[:20]
    if len(clean_name) < 2:
        raise HTTPException(400, "Pet name must be at least 2 characters")
    sp = SPECIES[species]
    now = time.time()
    with db_session() as conn:
        existing = conn.execute("SELECT user_id FROM pets WHERE user_id = ?", (user["id"],)).fetchone()
        if existing:
            raise HTTPException(400, "You already have a pet companion!")
        conn.execute(
            """INSERT INTO pets
               (user_id, name, species, stage, variant, level, xp, hunger, happiness, energy, hygiene,
                hp, max_hp, atk, defense, spd, coins, hat, owned_hats_json, wins, losses, sleeping, last_tick_at, created_at, updated_at)
               VALUES (?, ?, ?, 1, 'radiant', 1, 0, 90, 90, 95, 95, ?, ?, ?, ?, ?, 60, '', '[]', 0, 0, 0, ?, ?, ?)""",
            (user["id"], clean_name, species, sp["hp"], sp["hp"], sp["atk"], sp["def"], sp["spd"], now, now, now),
        )
        push_event(f"🥚 {user['tag']} adopted {sp['icon']} {clean_name} ({sp['name']})!", category="pet", conn=conn)
    board_hub.notify_sync("state")
    return get_pet_state(user)


def care_action(user: dict[str, Any], action: str) -> dict[str, Any]:
    now = time.time()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM pets WHERE user_id = ?", (user["id"],)).fetchone()
        if row is None:
            raise HTTPException(404, "Adopt a pet first!")
        pet = _row_to_pet(row, now)
        msg = ""

        if action == "feed":
            pet["sleeping"] = False
            pet["hunger"] = min(100.0, pet["hunger"] + 28)
            pet["happiness"] = min(100.0, pet["happiness"] + 6)
            pet["hp"] = min(pet["maxHp"], pet["hp"] + 15)
            xp_ok = now - _CARE_XP_COOLDOWN.get((user["id"], "feed"), 0.0) >= 60.0
            if xp_ok:
                _CARE_XP_COOLDOWN[(user["id"], "feed")] = now
                pet["xp"] += 6
            msg = f"Fed {pet['name']} a gourmet LAN snack!" + (" (+6 XP)" if xp_ok else "")
        elif action == "play":
            if pet["energy"] < 12:
                raise HTTPException(400, f"{pet['name']} is too tired — let them sleep!")
            pet["sleeping"] = False
            pet["energy"] = max(0.0, pet["energy"] - 12)
            pet["happiness"] = min(100.0, pet["happiness"] + 28)
            pet["hunger"] = max(0.0, pet["hunger"] - 6)
            pet["xp"] += 12
            pet["coins"] += 8
            msg = f"Played with {pet['name']}! (+12 XP, +8 coins)"
        elif action == "clean":
            pet["hygiene"] = 100.0
            pet["happiness"] = min(100.0, pet["happiness"] + 10)
            xp_ok = now - _CARE_XP_COOLDOWN.get((user["id"], "clean"), 0.0) >= 60.0
            if xp_ok:
                _CARE_XP_COOLDOWN[(user["id"], "clean")] = now
                pet["xp"] += 6
            msg = f"Sparkling clean! {pet['name']} smells like fresh ozone." + (" (+6 XP)" if xp_ok else "")
        elif action == "sleep":
            pet["sleeping"] = not pet["sleeping"]
            if pet["sleeping"]:
                msg = f"{pet['name']} curled up to recharge Energy over time 💤"
            else:
                msg = f"{pet['name']} woke up ready to rumble!"
        elif action in ("train_atk", "train_def", "train_spd"):
            if pet["energy"] < 20:
                raise HTTPException(400, "Need 20 Energy to train — let your pet rest!")
            pet["sleeping"] = False
            pet["energy"] = max(0.0, pet["energy"] - 20)
            pet["hunger"] = max(0.0, pet["hunger"] - 10)
            pet["hygiene"] = max(0.0, pet["hygiene"] - 8)
            pet["xp"] += 18
            if action == "train_atk":
                pet["atk"] += 1
                msg = f"{pet['name']} trained hard! (+1 ATK, +18 XP)"
            elif action == "train_def":
                pet["defense"] += 1
                msg = f"{pet['name']} toughened up! (+1 DEF, +18 XP)"
            else:
                pet["spd"] += 1
                msg = f"{pet['name']} ran agility drills! (+1 SPD, +18 XP)"
        else:
            raise HTTPException(400, "Unknown care action")

        evolved = _save_pet(conn, pet, now, user_tag=user["tag"])
    return {"message": msg, "evolved": evolved, **get_pet_state(user)}


def buy_or_equip_hat(user: dict[str, Any], hat_key: str) -> dict[str, Any]:
    if hat_key != "" and hat_key not in HATS:
        raise HTTPException(400, "Unknown hat")
    now = time.time()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM pets WHERE user_id = ?", (user["id"],)).fetchone()
        if row is None:
            raise HTTPException(404, "Adopt a pet first!")
        pet = _row_to_pet(row, now)
        if hat_key == "":
            pet["hat"] = ""
        elif hat_key in pet["ownedHats"]:
            pet["hat"] = hat_key
        else:
            cost = HATS[hat_key]["cost"]
            if pet["coins"] < cost:
                raise HTTPException(400, f"Need {cost} Pet Coins")
            pet["coins"] -= cost
            pet["ownedHats"].append(hat_key)
            pet["hat"] = hat_key
        _save_pet(conn, pet, now, user_tag=user["tag"])
    return get_pet_state(user)


def _simulate_battle(
    a_name: str, a_el: str, a_special: str, a_st: dict[str, int],
    b_name: str, b_el: str, b_special: str, b_st: dict[str, int],
    boost_element: str = "",
) -> tuple[bool, list[dict[str, Any]]]:
    """Turn-based elemental Tamagotchi duel simulation with full play-by-play frames for client animation!"""
    hp_a, max_a = a_st["hp"], a_st["hp"]
    hp_b, max_b = b_st["hp"], b_st["hp"]
    log: list[dict[str, Any]] = []
    a_turn = a_st["spd"] >= b_st["spd"]

    for turn in range(1, 25):
        if hp_a <= 0 or hp_b <= 0:
            break
        if a_turn:
            atk, dfn, el_atk, el_def = a_st["atk"], b_st["def"], a_el, b_el
            special_name = a_special
            use_special = (turn % 3 == 0)
            mult = 1.38 if use_special else 1.0
            eff = 1.25 if el_def in ELEMENT_STRONG.get(el_atk, set()) else 1.0
            surge = 1.20 if (boost_element and el_atk == boost_element) else 1.0
            crit = 1.5 if random.random() < 0.16 else 1.0
            dmg = max(4, round((atk * 1.45 - dfn * 0.55) * mult * eff * surge * crit * random.uniform(0.88, 1.14)))
            hp_b = max(0, hp_b - dmg)
            tag = ("⚡ SURGE! " if surge > 1 else "") + ("SUPER EFFECTIVE! " if eff > 1 else "") + ("CRIT! " if crit > 1 else "")
            move = special_name if use_special else "Strike"
            log.append({"turn": turn, "actor": "a", "move": move, "dmg": dmg, "crit": crit > 1, "eff": eff > 1,
                        "hpA": hp_a, "maxA": max_a, "hpB": hp_b, "maxB": max_b,
                        "text": f"{a_name} used {move}! {tag}-{dmg} HP"})
        else:
            atk, dfn, el_atk, el_def = b_st["atk"], a_st["def"], b_el, a_el
            special_name = b_special
            use_special = (turn % 3 == 0)
            mult = 1.38 if use_special else 1.0
            eff = 1.25 if el_def in ELEMENT_STRONG.get(el_atk, set()) else 1.0
            surge = 1.20 if (boost_element and el_atk == boost_element) else 1.0
            crit = 1.5 if random.random() < 0.14 else 1.0
            dmg = max(4, round((atk * 1.45 - dfn * 0.55) * mult * eff * surge * crit * random.uniform(0.88, 1.14)))
            hp_a = max(0, hp_a - dmg)
            tag = ("⚡ SURGE! " if surge > 1 else "") + ("SUPER EFFECTIVE! " if eff > 1 else "") + ("CRIT! " if crit > 1 else "")
            move = special_name if use_special else "Strike"
            log.append({"turn": turn, "actor": "b", "move": move, "dmg": dmg, "crit": crit > 1, "eff": eff > 1,
                        "hpA": hp_a, "maxA": max_a, "hpB": hp_b, "maxB": max_b,
                        "text": f"{b_name} used {move}! {tag}-{dmg} HP"})
        a_turn = not a_turn

    return hp_a > 0, log


def battle(user: dict[str, Any], opponent_id: str) -> dict[str, Any]:
    now = time.time()
    with db_session() as conn:
        nr_eff = game_mutators.get_effective("pets", conn=conn)
        boost_el = str(nr_eff.get("boostElement") or "")
        xp_mult = float(nr_eff.get("battleXpMult", 1.0))
        coin_mult = float(nr_eff.get("battleCoinMult", 1.0))
        row = conn.execute("SELECT * FROM pets WHERE user_id = ?", (user["id"],)).fetchone()
        if row is None:
            raise HTTPException(404, "Adopt a pet first!")
        pet = _row_to_pet(row, now, eff=nr_eff)
        if pet["energy"] < 15:
            raise HTTPException(400, f"{pet['name']} needs 15 Energy to battle — feed or rest first!")
        pet["sleeping"] = False
        pet["energy"] = max(0.0, pet["energy"] - 15)
        a_st = _effective_stats(pet)

        pve = next((x for x in PVE_CHALLENGERS if x["id"] == opponent_id), None)
        if pve:
            sp_b = SPECIES[pve["species"]]
            won, log = _simulate_battle(
                pet["name"], pet["element"], pet["special"], a_st,
                pve["name"], sp_b["element"], sp_b["special"],
                {"hp": pve["hp"], "atk": pve["atk"], "def": pve["def"], "spd": pve["spd"]},
                boost_element=boost_el,
            )
            # Anti-farm: PvE Wallboard PTS pays out at most once every 3 minutes (Coins & XP stay unlimited)
            recent_pve_pts = conn.execute(
                """SELECT 1 FROM pet_battles
                   WHERE challenger_id = ? AND mode = 'pve' AND reward_points > 0 AND created_at >= ? LIMIT 1""",
                (user["id"], now - 180.0),
            ).fetchone()
            pts_gain = (0 if recent_pve_pts else pve["pts"]) if won else 0
            coins_gain = max(1, round((pve["coins"] if won else 10) * coin_mult))
            xp_gain = max(1, round((pve["xp"] if won else 12) * xp_mult))
            pet["coins"] += coins_gain
            pet["xp"] += xp_gain
            if won:
                pet["wins"] += 1
                if pts_gain > 0:
                    award_points(user["id"], pts_gain, "pet", f"{pet['name']} defeated {pve['name']}", conn=conn)
                update_game_score(user["id"], "pet_score", 70, mode="add", conn=conn)
            else:
                pet["losses"] += 1
            bid = f"bat_{secrets.token_hex(4)}"
            conn.execute(
                "INSERT INTO pet_battles(id, challenger_id, defender_id, winner_id, mode, log_json, reward_points, created_at) VALUES (?, ?, ?, ?, 'pve', ?, ?, ?)",
                (bid, user["id"], pve["id"], user["id"] if won else pve["id"], json.dumps(log), pts_gain, now),
            )
            evolved = _save_pet(conn, pet, now, user_tag=user["tag"])
            board_hub.notify_sync("state")
            return {
                "battle": {
                    "id": bid, "won": won, "mode": "pve", "opponentName": pve["name"],
                    "opponentSpecies": pve["species"], "opponentIcon": sp_b["icon"], "opponentStage": pve["stage"],
                    "log": log, "points": pts_gain, "coins": coins_gain, "xp": xp_gain, "evolved": evolved,
                },
                **get_pet_state(user),
            }

        # Real LAN PvP Pet Duel!
        if opponent_id == user["id"]:
            raise HTTPException(400, "Challenge another player's pet!")
        t_row = conn.execute("SELECT p.*, u.tag FROM pets p JOIN users u ON u.id = p.user_id WHERE p.user_id = ?", (opponent_id,)).fetchone()
        if t_row is None:
            raise HTTPException(404, "Opponent pet not found")
        opp = _row_to_pet(t_row, now, eff=nr_eff)
        b_st = _effective_stats(opp)

        won, log = _simulate_battle(
            pet["name"], pet["element"], pet["special"], a_st,
            opp["name"], opp["element"], opp["special"], b_st,
            boost_element=boost_el,
        )
        # Anti-farm: max 1 PvP Wallboard PTS payout per rival every 15 minutes
        recent_pvp = conn.execute(
            """SELECT 1 FROM pet_battles
               WHERE challenger_id = ? AND defender_id = ? AND mode = 'pvp' AND reward_points > 0 AND created_at >= ? LIMIT 1""",
            (user["id"], opponent_id, now - 900.0),
        ).fetchone()
        pts_gain = (0 if recent_pvp else 12) if won else 0
        coins_gain = max(1, round((45 if won else 12) * coin_mult))
        xp_gain = max(1, round((40 if won else 16) * xp_mult))
        pet["coins"] += coins_gain
        pet["xp"] += xp_gain
        if won:
            pet["wins"] += 1
            opp["losses"] += 1
            if pts_gain > 0:
                award_points(user["id"], pts_gain, "pet", f"Pet Duel win: {pet['name']} beat {opp['name']}", conn=conn)
            update_game_score(user["id"], "pet_score", 100, mode="add", conn=conn)
            pts_txt = f" (+{pts_gain} pts)" if pts_gain > 0 else ""
            push_event(f"🐾 PET DUEL! {user['tag']}'s {pet['icon']}{pet['name']} KO'd {t_row['tag']}'s {opp['icon']}{opp['name']}!{pts_txt}", category="pet", conn=conn)
            if pet["wins"] >= 5:
                grant_achievement(user["id"], "pet_champ", "🏆 PET CHAMPION", conn=conn)
        else:
            pet["losses"] += 1
            opp["wins"] += 1
            opp["xp"] += 20

        bid = f"bat_{secrets.token_hex(4)}"
        conn.execute(
            "INSERT INTO pet_battles(id, challenger_id, defender_id, winner_id, mode, log_json, reward_points, created_at) VALUES (?, ?, ?, ?, 'pvp', ?, ?, ?)",
            (bid, user["id"], opponent_id, user["id"] if won else opponent_id, json.dumps(log), pts_gain, now),
        )
        evolved = _save_pet(conn, pet, now, user_tag=user["tag"])
        _save_pet(conn, opp, now, user_tag=t_row["tag"])

    board_hub.notify_sync("state")
    return {
        "battle": {
            "id": bid, "won": won, "mode": "pvp", "opponentName": opp["name"], "opponentOwner": t_row["tag"],
            "opponentSpecies": opp["species"], "opponentIcon": opp["icon"], "opponentStage": opp["stage"],
            "log": log, "points": pts_gain, "coins": coins_gain, "xp": xp_gain, "evolved": evolved,
        },
        **get_pet_state(user),
    }


def summary() -> dict[str, Any]:
    with db_session() as conn:
        rows = conn.execute(
            """SELECT p.name, p.species, p.level, p.wins, u.tag
               FROM pets p JOIN users u ON u.id = p.user_id
               ORDER BY p.wins DESC, p.level DESC LIMIT 4"""
        ).fetchall()
    return {
        "top": [[r["name"], SPECIES.get(r["species"], SPECIES["emberling"])["icon"], r["tag"], r["wins"], r["level"]] for r in rows],
    }
