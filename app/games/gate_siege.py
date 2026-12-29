"""Gate Siege ('The Fake Mobile Ad, Made Real'): 3D-perspective bridge army runner & boss siege.

Real persistent progression backed by SQLite (`siege_profiles`):
  - Infinite campaign stages cycling across 5 distinct visual realms (Crimson Citadel,
    Frostspire Bridge, Sunforge Causeway, Void Bastion, Dragon's Keep)
  - 5 unlockable Hero Commanders with distinct weapons & firing archetypes
  - 5 permanent Armory upgrades bought with Siege Gold
  - Server-tracked runs, LAN leaderboard, achievements, anti-pump Wallboard PTS rewards,
    and full Reshape the Night stacking mutator integration!
"""
import json
import math
import secrets
import time
from typing import Any

from fastapi import HTTPException

from app import game_mutators
from app.board import grant_achievement, push_event
from app.db import db_session
from app.economy import award_points, update_game_score
from app.ws_bridge import board_hub

# In-memory active runs map: run_id -> {user_id, stage, started_at, gold_mult}
# (Single-worker invariant guarantees consistency)
_ACTIVE_RUNS: dict[str, dict[str, Any]] = {}

BIOMES: list[dict[str, Any]] = [
    {
        "key": "crimson",
        "name": "Crimson Citadel",
        "bossName": "IRON DREADNOUGHT",
        "accent": "#ff5a2b",
        "skyTop": "#0e0412",
        "skyMid": "#2b0a1a",
        "skyLow": "#5c1622",
        "chasm": "#ff3b14",
        "stoneA": "#261d2b",
        "stoneB": "#1d1622",
        "wall": "#38283e",
        "particle": "ember",
    },
    {
        "key": "frost",
        "name": "Frostspire Bridge",
        "bossName": "GLACIAL WYRM",
        "accent": "#38e8ff",
        "skyTop": "#040d1c",
        "skyMid": "#0c2240",
        "skyLow": "#19486b",
        "chasm": "#00c8ff",
        "stoneA": "#1c2c42",
        "stoneB": "#152336",
        "wall": "#2e4869",
        "particle": "snow",
    },
    {
        "key": "sunforge",
        "name": "Sunforge Causeway",
        "bossName": "OBSIDIAN PHARAOH",
        "accent": "#ffbe2e",
        "skyTop": "#170b06",
        "skyMid": "#451e0d",
        "skyLow": "#8c4414",
        "chasm": "#ff9900",
        "stoneA": "#38281c",
        "stoneB": "#2b1e15",
        "wall": "#593e28",
        "particle": "dust",
    },
    {
        "key": "void",
        "name": "Void Bastion",
        "bossName": "ASTRAL TITAN",
        "accent": "#d946ef",
        "skyTop": "#070317",
        "skyMid": "#1b093d",
        "skyLow": "#3b1066",
        "chasm": "#c026d3",
        "stoneA": "#20173a",
        "stoneB": "#17112b",
        "wall": "#372663",
        "particle": "star",
    },
    {
        "key": "dragon",
        "name": "Dragon's Keep",
        "bossName": "EMBER OVERLORD",
        "accent": "#ffe14d",
        "skyTop": "#09040a",
        "skyMid": "#260814",
        "skyLow": "#661414",
        "chasm": "#ff6a00",
        "stoneA": "#291a1e",
        "stoneB": "#1e1215",
        "wall": "#47272e",
        "particle": "ember",
    },
]

HEROES: dict[str, dict[str, Any]] = {
    "vanguard": {
        "key": "vanguard",
        "name": "Vanguard Knight",
        "title": "Pulse Carbine · Balanced",
        "cost": 0,
        "color": "#25e8ff",
        "trim": "#ffe36e",
        "weapon": "carbine",
        "dmgMult": 1.0,
        "rateMult": 1.0,
        "spread": 1,
        "pierce": 0,
        "splash": 0.0,
        "bonusSquad": 2,
        "desc": "Rapid cobalt pulse carbine and +2 bonus vanguard troopers at run start.",
    },
    "scatter": {
        "key": "scatter",
        "name": "Scatter Gunner",
        "title": "Tri-Spread · Gate Breaker",
        "cost": 350,
        "color": "#ff882e",
        "trim": "#fff2a6",
        "weapon": "scatter",
        "dmgMult": 0.72,
        "rateMult": 0.92,
        "spread": 3,
        "pierce": 0,
        "splash": 0.0,
        "bonusSquad": 0,
        "desc": "Fires 3-round fan volleys that flip red math gates and shred wide swarms.",
    },
    "railgun": {
        "key": "railgun",
        "name": "Railgun Sniper",
        "title": "Piercing Beam · Armor Shred",
        "cost": 900,
        "color": "#38f6ff",
        "trim": "#ffffff",
        "weapon": "rail",
        "dmgMult": 1.48,
        "rateMult": 0.82,
        "spread": 1,
        "pierce": 3,
        "splash": 0.0,
        "bonusSquad": 0,
        "desc": "Hyper-velocity cyan rail bolts punch straight through 4 enemies in a line.",
    },
    "pyro": {
        "key": "pyro",
        "name": "Pyro Bombardier",
        "title": "Thermal Shells · AoE Blast",
        "cost": 1800,
        "color": "#ff3b5c",
        "trim": "#ffe14d",
        "weapon": "pyro",
        "dmgMult": 1.32,
        "rateMult": 0.88,
        "spread": 1,
        "pierce": 0,
        "splash": 0.16,
        "bonusSquad": 2,
        "desc": "Incendiary plasma rounds detonate on impact, scorching clustered enemy ranks.",
    },
    "archon": {
        "key": "archon",
        "name": "Sovereign Archon",
        "title": "Twin Plasma · Orbital Lance",
        "cost": 3500,
        "color": "#ffe36e",
        "trim": "#ff2bd6",
        "weapon": "archon",
        "dmgMult": 1.25,
        "rateMult": 1.15,
        "spread": 2,
        "pierce": 1,
        "splash": 0.08,
        "bonusSquad": 4,
        "desc": "Twin gilded piercing lances, +4 elite guards, and periodic Orbital Strike beams!",
    },
}

UPGRADES: dict[str, dict[str, Any]] = {
    "squad": {
        "key": "squad",
        "name": "Starting Squad",
        "desc": "+2 starting soldiers every run",
        "baseCost": 60,
        "scale": 1.42,
        "maxLv": 15,
    },
    "firepower": {
        "key": "firepower",
        "name": "Firepower",
        "desc": "+18% bullet damage per level",
        "baseCost": 75,
        "scale": 1.45,
        "maxLv": 15,
    },
    "firerate": {
        "key": "firerate",
        "name": "Fire Rate",
        "desc": "+10% volley fire cadence per level",
        "baseCost": 90,
        "scale": 1.48,
        "maxLv": 12,
    },
    "crit": {
        "key": "crit",
        "name": "Crit & Armor Break",
        "desc": "+5% crit chance & +15% crit power",
        "baseCost": 110,
        "scale": 1.50,
        "maxLv": 10,
    },
    "greed": {
        "key": "greed",
        "name": "War Chest",
        "desc": "+18% Siege Gold earned from kills & bosses",
        "baseCost": 85,
        "scale": 1.46,
        "maxLv": 10,
    },
}


def upgrade_cost(key: str, level: int) -> int:
    u = UPGRADES[key]
    return int(round(u["baseCost"] * (u["scale"] ** level)))


def _biome_for_stage(stage: int, forced: str = "") -> dict[str, Any]:
    if forced:
        m = next((b for b in BIOMES if b["key"] == forced), None)
        if m:
            return m
    return BIOMES[(max(1, stage) - 1) % len(BIOMES)]


def _load_or_create_profile(conn: Any, user_id: str, now: float) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM siege_profiles WHERE user_id = ?", (user_id,)).fetchone()
    if row is None:
        conn.execute(
            """INSERT INTO siege_profiles
               (user_id, gold, best_stage, best_score, max_army, bosses_slain, runs_played,
                hero, owned_heroes_json, upgrades_json, last_pts_at, updated_at)
               VALUES (?, 100, 0, 0, 6, 0, 0, 'vanguard', '["vanguard"]', '{}', 0, ?)""",
            (user_id, now),
        )
        row = conn.execute("SELECT * FROM siege_profiles WHERE user_id = ?", (user_id,)).fetchone()

    owned = json.loads(row["owned_heroes_json"] or '["vanguard"]')
    if "vanguard" not in owned:
        owned.insert(0, "vanguard")
    raw_up = json.loads(row["upgrades_json"] or "{}")
    win_streak = int(raw_up.get("_winStreak", 0))
    best_streak = int(raw_up.get("_bestStreak", 0))
    upgrades = {k: int(v) for k, v in raw_up.items() if not str(k).startswith("_")}
    hero_key = row["hero"] if row["hero"] in HEROES and row["hero"] in owned else "vanguard"

    return {
        "userId": user_id,
        "gold": int(row["gold"]),
        "bestStage": int(row["best_stage"]),
        "nextStage": int(row["best_stage"]) + 1,
        "bestScore": int(row["best_score"]),
        "maxArmy": int(row["max_army"]),
        "bossesSlain": int(row["bosses_slain"]),
        "runsPlayed": int(row["runs_played"]),
        "winStreak": win_streak,
        "bestStreak": best_streak,
        "streakGoldMult": round(1.0 + min(5, max(0, win_streak)) * 0.05, 2),
        "hero": hero_key,
        "ownedHeroes": owned,
        "upgrades": upgrades,
        "_rawUpgrades": raw_up,
        "lastPtsAt": float(row["last_pts_at"]),
    }


def _compute_combat_stats(profile: dict[str, Any], nr_eff: dict[str, Any]) -> dict[str, Any]:
    up = profile["upgrades"]
    h = HEROES[profile["hero"]]
    sq_lv = int(up.get("squad", 0))
    fp_lv = int(up.get("firepower", 0))
    fr_lv = int(up.get("firerate", 0))
    cr_lv = int(up.get("crit", 0))
    gr_lv = int(up.get("greed", 0))

    army_mult = float(nr_eff.get("armyBonusMult", 1.0))
    rate_nr = float(nr_eff.get("fireRateMult", 1.0))
    gold_nr = float(nr_eff.get("goldMult", 1.0))
    enemy_hp_nr = float(nr_eff.get("enemyHpMult", 1.0))

    start_squad = max(4, int(round((6 + sq_lv * 2 + h["bonusSquad"]) * army_mult)))
    base_dmg = round(10.0 * (1.0 + 0.18 * fp_lv) * h["dmgMult"], 2)
    fire_rate = round(3.8 * (1.0 + 0.10 * fr_lv) * h["rateMult"] * rate_nr, 2)
    crit_chance = min(0.65, round(0.08 + 0.05 * cr_lv, 3))
    crit_mult = round(1.65 + 0.15 * cr_lv, 2)
    gold_mult = round((1.0 + 0.18 * gr_lv) * gold_nr, 2)

    return {
        "startSquad": start_squad,
        "damage": base_dmg,
        "fireRate": fire_rate,
        "critChance": crit_chance,
        "critMult": crit_mult,
        "goldMult": gold_mult,
        "enemyHpMult": enemy_hp_nr,
        "hero": h,
    }


def get_siege_state(user: dict[str, Any]) -> dict[str, Any]:
    now = time.time()
    nr = game_mutators.get_game_state("siege")
    with db_session() as conn:
        prof = _load_or_create_profile(conn, user["id"], now)
        leaders = [
            {
                "id": r["id"],
                "tag": r["tag"],
                "emoji": r["emoji"],
                "bestStage": int(r["best_stage"]),
                "bestScore": int(r["best_score"]),
                "maxArmy": int(r["max_army"]),
                "bossesSlain": int(r["bosses_slain"]),
                "hero": r["hero"],
            }
            for r in conn.execute(
                """SELECT u.id, u.tag, u.emoji, s.best_stage, s.best_score, s.max_army, s.bosses_slain, s.hero
                   FROM siege_profiles s JOIN users u ON u.id = s.user_id
                   ORDER BY s.best_stage DESC, s.best_score DESC LIMIT 12"""
            ).fetchall()
        ]

    up_shop = {}
    for k, u in UPGRADES.items():
        lv = int(prof["upgrades"].get(k, 0))
        up_shop[k] = {
            **u,
            "level": lv,
            "nextCost": upgrade_cost(k, lv) if lv < u["maxLv"] else None,
        }

    # Compute closest next progression goal (Endowed Goal-Gradient bar on result screen!)
    candidates: list[dict[str, Any]] = []
    for k, u in up_shop.items():
        if u["nextCost"] is not None:
            cost = int(u["nextCost"])
            candidates.append({
                "type": "upgrade",
                "key": k,
                "name": f"{u['name']} Lv{u['level'] + 1}",
                "cost": cost,
                "gold": prof["gold"],
                "pct": min(100, int(round((prof["gold"] / max(1, cost)) * 100))),
                "ready": prof["gold"] >= cost,
            })
    for hk, h in HEROES.items():
        if hk not in prof["ownedHeroes"]:
            cost = int(h["cost"])
            candidates.append({
                "type": "hero",
                "key": hk,
                "name": h["name"],
                "cost": cost,
                "gold": prof["gold"],
                "pct": min(100, int(round((prof["gold"] / max(1, cost)) * 100))),
                "ready": prof["gold"] >= cost,
            })
    # Pick highest progress (or cheapest ready goal; prefer next hero if >= 65% funded!)
    next_goal = None
    if candidates:
        hero_close = [c for c in candidates if c["type"] == "hero" and c["pct"] >= 65]
        if hero_close:
            hero_close.sort(key=lambda c: (-c["pct"], c["cost"]))
            next_goal = hero_close[0]
        else:
            candidates.sort(key=lambda c: (-c["pct"], c["cost"]))
            next_goal = candidates[0]

    # Compute next LAN Rival directly above this player on the leaderboard (Social Comparison!)
    next_rival = None
    my_idx = next((i for i, r in enumerate(leaders) if r["id"] == user["id"]), None)
    if my_idx is not None and my_idx > 0:
        next_rival = leaders[my_idx - 1]
    elif my_idx is None and leaders:
        # Not yet ranked in top 12 -> target the bottom-most ranked rival with a nonzero score
        other_leaders = [r for r in leaders if r["id"] != user["id"] and r["bestScore"] > 0]
        if other_leaders:
            next_rival = other_leaders[-1]

    pub_prof = {k: v for k, v in prof.items() if not k.startswith("_")}
    stats = _compute_combat_stats(prof, nr["effective"])
    return {
        "profile": pub_prof,
        "stats": stats,
        "heroes": HEROES,
        "upgrades": up_shop,
        "biomes": BIOMES,
        "leaderboard": leaders,
        "nextGoal": next_goal,
        "nextRival": next_rival,
        "nightRules": nr,
        "now": now,
    }


def buy_upgrade(user: dict[str, Any], key: str) -> dict[str, Any]:
    if key not in UPGRADES:
        raise HTTPException(400, "Unknown Armory upgrade")
    u = UPGRADES[key]
    now = time.time()
    with db_session() as conn:
        prof = _load_or_create_profile(conn, user["id"], now)
        lv = int(prof["upgrades"].get(key, 0))
        if lv >= u["maxLv"]:
            raise HTTPException(400, f"{u['name']} is already maxed out!")
        cost = upgrade_cost(key, lv)
        if prof["gold"] < cost:
            raise HTTPException(400, f"Need {cost} Siege Gold (have {prof['gold']})")
        prof["gold"] -= cost
        raw_up = dict(prof.get("_rawUpgrades") or prof["upgrades"])
        raw_up[key] = lv + 1
        conn.execute(
            "UPDATE siege_profiles SET gold = ?, upgrades_json = ?, updated_at = ? WHERE user_id = ?",
            (prof["gold"], json.dumps(raw_up), now, user["id"]),
        )
    return {"upgraded": key, "level": lv + 1, **get_siege_state(user)}


def buy_or_equip_hero(user: dict[str, Any], hero_key: str) -> dict[str, Any]:
    if hero_key not in HEROES:
        raise HTTPException(400, "Unknown Hero Commander")
    h = HEROES[hero_key]
    now = time.time()
    purchased = False
    with db_session() as conn:
        prof = _load_or_create_profile(conn, user["id"], now)
        if hero_key not in prof["ownedHeroes"]:
            if prof["gold"] < h["cost"]:
                raise HTTPException(400, f"Need {h['cost']} Siege Gold to recruit {h['name']} (have {prof['gold']})")
            prof["gold"] -= h["cost"]
            prof["ownedHeroes"].append(hero_key)
            purchased = True
            push_event(f"⚔️ {user['tag']} recruited Hero Commander {h['name']} in Gate Siege!", category="siege", conn=conn)
        prof["hero"] = hero_key
        conn.execute(
            "UPDATE siege_profiles SET gold = ?, hero = ?, owned_heroes_json = ?, updated_at = ? WHERE user_id = ?",
            (prof["gold"], hero_key, json.dumps(prof["ownedHeroes"]), now, user["id"]),
        )
    if purchased:
        board_hub.notify_sync("state")
    return {"hero": hero_key, "purchased": purchased, **get_siege_state(user)}


def start_run(user: dict[str, Any], stage: int) -> dict[str, Any]:
    now = time.time()
    nr = game_mutators.get_game_state("siege")
    with db_session() as conn:
        prof = _load_or_create_profile(conn, user["id"], now)
        max_allowed = prof["bestStage"] + 1
        chosen = max(1, min(int(stage), max_allowed))

    stats = _compute_combat_stats(prof, nr["effective"])
    biome = _biome_for_stage(chosen, str(nr["effective"].get("forcedBiome") or ""))
    run_id = f"sg_{secrets.token_hex(6)}"

    # Prune stale runs older than 15 minutes
    cutoff = now - 900.0
    for k in [rk for rk, rv in _ACTIVE_RUNS.items() if rv["startedAt"] < cutoff]:
        _ACTIVE_RUNS.pop(k, None)

    _ACTIVE_RUNS[run_id] = {
        "userId": user["id"],
        "stage": chosen,
        "startedAt": now,
        "goldMult": stats["goldMult"],
    }
    return {
        "runId": run_id,
        "stage": chosen,
        "biome": biome,
        "stats": stats,
        "nightRules": nr,
    }


def finish_run(
    user: dict[str, Any],
    *,
    run_id: str,
    stage: int,
    victory: bool,
    score: int,
    peak_army: int,
    kills: int,
    gates_flipped: int,
    boss_killed: bool,
    duration_secs: float,
    grazes: int = 0,
    goblins_slain: int = 0,
    boss_hp_pct_left: int = 0,
    no_hit_boss: bool = False,
    max_combo: int = 0,
    relic_name: str = "",
) -> dict[str, Any]:
    now = time.time()
    run = _ACTIVE_RUNS.pop(run_id, None)
    if run is None or run["userId"] != user["id"]:
        raise HTTPException(400, "Invalid or already submitted Siege run")

    actual_stage = int(run["stage"])
    elapsed = max(1.0, now - float(run["startedAt"]))
    # Guard against instant spoofed victories (< 6s elapsed for a full boss stage)
    if victory and elapsed < 6.0 and duration_secs < 6.0:
        raise HTTPException(400, "Run completed too quickly to validate")

    # Sanity-clamp reported stats to generous, honest gameplay bounds
    c_kills = max(0, min(int(kills), 500 + actual_stage * 80))
    c_army = max(1, min(int(peak_army), 1500))
    c_gates = max(0, min(int(gates_flipped), 60))
    c_score = max(0, min(int(score), 500000 + actual_stage * 60000))
    c_grazes = max(0, min(int(grazes), 50))
    c_goblins = max(0, min(int(goblins_slain), 2))
    c_boss_pct = max(0, min(int(boss_hp_pct_left), 100))
    c_combo = max(0, min(int(max_combo), 500))
    c_boss = bool(victory and boss_killed)
    c_relic = " ".join(str(relic_name or "").split())[:40]

    # Mastery Grade (rewards skill expression & near-miss mastery!)
    if victory and (no_hit_boss or c_combo >= 80 or c_grazes >= 2):
        grade = "S+"
    elif victory and (c_combo >= 40 or c_army >= 60):
        grade = "S"
    elif victory:
        grade = "A"
    elif c_boss_pct > 0 and c_boss_pct <= 35:
        grade = "B"
    else:
        grade = "C"

    pts_earned = 0
    first_clear = False
    goblin_bonus_gold = c_goblins * (65 + actual_stage * 25)
    with db_session() as conn:
        prof = _load_or_create_profile(conn, user["id"], now)
        prev_best_score = prof["bestScore"]
        new_streak = (prof["winStreak"] + 1) if victory else 0
        best_streak = max(prof["bestStreak"], new_streak)
        streak_mult = round(1.0 + min(5, new_streak) * 0.05, 2) if victory else 1.0

        gold_mult = float(run.get("goldMult", 1.0)) * streak_mult
        base_gold = (
            22 + actual_stage * 18 + c_kills * 2 + c_gates * 8
            + c_grazes * 6 + goblin_bonus_gold
            + (90 + actual_stage * 40 if victory else 0)
        )
        gold_earned = max(15, int(round(base_gold * gold_mult)))

        if victory and actual_stage > prof["bestStage"]:
            first_clear = True
            prof["bestStage"] = actual_stage
            pts_earned = min(22, 12 + actual_stage * 2)
        else:
            # Anti-pump: repeat runs earn Wallboard PTS at most once every 2 minutes
            if now - prof["lastPtsAt"] >= 120.0:
                if victory:
                    pts_earned = min(8, 4 + actual_stage // 2)
                elif c_kills >= 8 or c_score >= 300:
                    pts_earned = 3

        prof["gold"] += gold_earned
        prof["bestScore"] = max(prof["bestScore"], c_score)
        prof["maxArmy"] = max(prof["maxArmy"], c_army)
        prof["runsPlayed"] += 1
        if c_boss:
            prof["bossesSlain"] += 1
        if pts_earned > 0:
            prof["lastPtsAt"] = now

        raw_up = dict(prof.get("_rawUpgrades") or prof["upgrades"])
        raw_up["_winStreak"] = new_streak
        raw_up["_bestStreak"] = best_streak

        conn.execute(
            """UPDATE siege_profiles
               SET gold=?, best_stage=?, best_score=?, max_army=?, bosses_slain=?,
                   runs_played=?, upgrades_json=?, last_pts_at=?, updated_at=?
               WHERE user_id=?""",
            (
                prof["gold"], prof["bestStage"], prof["bestScore"], prof["maxArmy"],
                prof["bossesSlain"], prof["runsPlayed"], json.dumps(raw_up),
                prof["lastPtsAt"], now, user["id"],
            ),
        )

        # Unified score = Stage weight + Best Score
        combined_score = prof["bestStage"] * 1000 + prof["bestScore"]
        update_game_score(user["id"], "siege_score", combined_score, mode="max", conn=conn)

        if pts_earned > 0:
            label = f"Gate Siege Stage {actual_stage} {'FIRST CLEAR!' if first_clear else ('Cleared' if victory else 'Run')}"
            award_points(user["id"], pts_earned, "siege", label, conn=conn)

        if victory:
            grant_achievement(user["id"], "siege_clear1", "⚔️ GATE BREAKER", conn=conn)
            if first_clear:
                biome = _biome_for_stage(actual_stage)
                push_event(
                    f"⚔️ {user['tag']} crushed Stage {actual_stage} ({biome['bossName']}) in Gate Siege with {c_army} troops! [{grade}] (+{pts_earned} pts)",
                    category="siege",
                    conn=conn,
                )
        if c_army >= 150:
            grant_achievement(user["id"], "siege_army150", "🔥 UNSTOPPABLE ARMY", conn=conn)
        if prof["bestStage"] >= 5:
            grant_achievement(user["id"], "siege_stage5", "👑 SIEGE SOVEREIGN", conn=conn)
        if prof["bossesSlain"] >= 3:
            grant_achievement(user["id"], "siege_boss3", "💣 BOSS SLAYER", conn=conn)

    board_hub.notify_sync("state")
    return {
        "result": {
            "stage": actual_stage,
            "victory": victory,
            "firstClear": first_clear,
            "newPersonalBest": c_score > prev_best_score and prev_best_score > 0,
            "score": c_score,
            "peakArmy": c_army,
            "kills": c_kills,
            "gatesFlipped": c_gates,
            "grazes": c_grazes,
            "goblinsSlain": c_goblins,
            "goblinBonusGold": goblin_bonus_gold,
            "bossHpPctLeft": 0 if victory else c_boss_pct,
            "maxCombo": c_combo,
            "relicName": c_relic,
            "grade": grade,
            "winStreak": new_streak,
            "streakGoldMult": streak_mult,
            "goldEarned": gold_earned,
            "pointsEarned": pts_earned,
        },
        **get_siege_state(user),
    }


def summary() -> dict[str, Any]:
    with db_session() as conn:
        rows = conn.execute(
            """SELECT u.tag, u.emoji, s.best_stage, s.best_score, s.max_army, s.hero
               FROM siege_profiles s JOIN users u ON u.id = s.user_id
               ORDER BY s.best_stage DESC, s.best_score DESC LIMIT 5"""
        ).fetchall()
    return {
        "top": [[r["tag"], r["emoji"], int(r["best_stage"]), int(r["best_score"]), int(r["max_army"])] for r in rows],
    }
