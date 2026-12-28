"""Reshape the Night — Stacking AI Game Mutator Engine & Paid Rollback System.

Players spend unified LAN Points to stack persistent AI-interpreted rules onto any of the
5 LAN games (Blob Arena, Tower Defense, Night Farm, Vampire Wars, Pet Battle).

Key design guarantees:
  1. Prompts BUILD UPON EACH OTHER: each game maintains an ordered stack of up to 6 active
     layers whose numeric deltas compose multiplicatively/additively into live game modifiers.
  2. Immutable Bend HVM2 Gate: every candidate layer is evaluated on the COMPOSED effective
     state by `laws/game_laws.bend` (fail-closed, SHA-256 sealed). Vetoed prompts refund PTS.
  3. Paid Player Rollback ("Purge"): any player can spend 60 PTS to remove a specific stacked
     rule from a game, or 125 PTS to reset a game back to Vanilla. The Host can always purge
     or reset any layer for 0 PTS.
  4. Auto-Checkpoint Integration: every stack push/purge snapshots an `auto-pre-mutation`
     checkpoint first, and Safe Restore reverts `game_mutators` alongside the TV!
"""
import json
import re
import secrets
import time
from typing import Any

import httpx
from fastapi import HTTPException

from app import auth, bend_judge
from app.board import push_event
from app.config import settings
from app.db import db_session, kv_get, kv_set
from app.economy import POINT_COSTS, InsufficientPointsError, award_points, get_balance, spend_points
from app.llm_wallboard import (
    _check_prompt_allowed,
    _extract_json,
    get_oracle_config,
    resolve_ollama_model,
)
from app.ws_bridge import board_hub

MAX_STACK_DEPTH = 6
KV_MUTATORS_KEY = "game_mutators"
KV_HISTORY_KEY = "game_mutator_history"

_STACK_CACHE: dict[str, Any] = {"at": 0.0, "stacks": None}


def invalidate_cache() -> None:
    _STACK_CACHE["at"] = 0.0
    _STACK_CACHE["stacks"] = None


def _load_cached_stacks() -> dict[str, list[dict[str, Any]]]:
    now = time.time()
    cached = _STACK_CACHE.get("stacks")
    if cached is not None and (now - float(_STACK_CACHE.get("at", 0.0))) < 1.0:
        return cached
    try:
        stacks = _load_all_stacks()
    except Exception:
        stacks = {gk: [] for gk in GAMES_META}
    _STACK_CACHE["stacks"] = stacks
    _STACK_CACHE["at"] = now
    return stacks


def get_effective_fast(game: str) -> dict[str, Any]:
    """Zero-overhead cached lookup safe to call inside 30fps game ticks."""
    if game not in GAMES_META:
        return {}
    stacks = _load_cached_stacks()
    return compose_effective(game, stacks.get(game, []))


def get_game_state_fast(game: str) -> dict[str, Any]:
    """Compact cached Night Rules summary for real-time WS snapshots."""
    stacks = _load_cached_stacks()
    stack = stacks.get(game, [])
    eff = compose_effective(game, stack)
    return {
        "game": game,
        "stackDepth": len(stack),
        "maxDepth": MAX_STACK_DEPTH,
        "effective": eff,
        "badges": format_effective_badges(game, eff),
        "layers": [
            {"id": l.get("id"), "title": l.get("title"), "userTag": l.get("userTag"), "accent": l.get("accent")}
            for l in stack
        ],
    }

GAMES_META: dict[str, dict[str, Any]] = {
    "blob": {
        "key": "blob",
        "name": "Blob Arena",
        "icon": "🫧",
        "accent": "#25e8ff",
        "path": "/game",
        "tagline": "Pure Season 1 agar.io physics, pellets, merge pace & arena aura (no guns/perks).",
        "examples": [
            "Hyper-speed neon feast with dense pellets",
            "Slow-motion giant blobs and mega-mass food",
            "Rapid split-merge chaos in deep crimson mist",
        ],
    },
    "td": {
        "key": "td",
        "name": "Tower Defense",
        "icon": "🗼",
        "accent": "#ff8844",
        "path": "/td",
        "tagline": "Enemy speed & HP, tower firepower & range, and wave gold payouts.",
        "examples": [
            "Glass-cannon overdrive: +30% tower damage, +25% enemy speed",
            "Armored boss siege with +35% enemy HP and +30% wave gold",
            "Sniper watchtowers: +20% tower range and brisker waves",
        ],
    },
    "farm": {
        "key": "farm",
        "name": "Night Farm",
        "icon": "🌾",
        "accent": "#5ad25a",
        "path": "/farm",
        "tagline": "Forced global weather, crop growth pace, golden mutant odds & gold yields.",
        "examples": [
            "Eternal Blood Moon with +15% mutant chance",
            "LAN Monsoon storm: auto-rain and +35% faster growth",
            "Harvest Festival: sparkling +30% crop sell gold",
        ],
    },
    "vampire": {
        "key": "vampire",
        "name": "Vampire Wars",
        "icon": "🧛",
        "accent": "#ff4d6d",
        "path": "/vampire",
        "tagline": "Energy/HP/Rage regen speed, mission Blood loot, Minion income & XP flow.",
        "examples": [
            "Blood Frenzy: +30% mission Blood and +25% faster regen",
            "Minion Syndicate Boom: +35% hourly Minion Blood",
            "Elder Duel Night: +35% XP from missions and duels",
        ],
    },
    "pets": {
        "key": "pets",
        "name": "Pet Battle",
        "icon": "🥚",
        "accent": "#c05cff",
        "path": "/pets",
        "tagline": "Elemental damage surge, battle XP & coins, care decay pace & sleep recovery.",
        "examples": [
            "Electric Overload: +20% Electric damage & +30% battle XP",
            "Cozy Slumber Party: half hunger decay and +35% sleep regen",
            "Shadow Tournament: Shadow surge & +30% battle coins",
        ],
    },
    "siege": {
        "key": "siege",
        "name": "Gate Siege",
        "icon": "⚔️",
        "accent": "#ff5a2b",
        "path": "/siege",
        "tagline": "Bridge army starting boost, weapon fire rate, enemy & boss HP, gold loot & realm override.",
        "examples": [
            "Hyper Bullet Storm: +35% fire rate & +25% starting army",
            "Frostspire Raid: force Frostspire biome with +35% Siege Gold",
            "Nightmare Boss Rush: +35% enemy HP and +40% Siege Gold",
        ],
    },
}

ALLOWED_WEATHERS = {"", "sunny", "rain", "bloodmoon", "festival"}
ALLOWED_ELEMENTS = {"", "fire", "water", "nature", "electric", "shadow", "metal"}
ALLOWED_BIOMES = {"", "crimson", "frost", "sunforge", "void", "dragon"}
HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

# Per-game tunable knob specs: (kind, default, label, is_econ)
# kind: "mult" (multiplies across stack), "add" (adds across stack), "choice" (topmost non-empty wins)
KNOB_SPECS: dict[str, dict[str, tuple[str, Any, str, bool]]] = {
    "blob": {
        "speedMult": ("mult", 1.0, "Move Speed", False),
        "foodDensity": ("mult", 1.0, "Food Density", False),
        "pelletMass": ("mult", 1.0, "Pellet Mass", False),
        "mergeTimeMult": ("mult", 1.0, "Merge Time", False),
        "arenaTint": ("choice", "", "Arena Aura", False),
    },
    "td": {
        "enemySpeedMult": ("mult", 1.0, "Enemy Speed", False),
        "enemyHpMult": ("mult", 1.0, "Enemy HP", False),
        "towerDmgMult": ("mult", 1.0, "Tower DMG", False),
        "towerRangeMult": ("mult", 1.0, "Tower Range", False),
        "waveGoldMult": ("mult", 1.0, "Wave Gold", True),
    },
    "farm": {
        "growthSpeedMult": ("mult", 1.0, "Growth Speed", False),
        "mutantBonus": ("add", 0.0, "Mutant Chance", False),
        "sellGoldMult": ("mult", 1.0, "Crop Gold", True),
        "forcedWeather": ("choice", "", "Weather Override", False),
    },
    "vampire": {
        "regenSpeedMult": ("mult", 1.0, "Vitals Regen", False),
        "missionBloodMult": ("mult", 1.0, "Mission Blood", True),
        "minionIncomeMult": ("mult", 1.0, "Minion Income", True),
        "xpMult": ("mult", 1.0, "Vampire XP", True),
    },
    "pets": {
        "boostElement": ("choice", "", "Element Surge", False),
        "battleXpMult": ("mult", 1.0, "Battle XP", True),
        "battleCoinMult": ("mult", 1.0, "Battle Coins", True),
        "careDecayMult": ("mult", 1.0, "Care Decay", False),
        "sleepRegenMult": ("mult", 1.0, "Sleep Regen", False),
    },
    "siege": {
        "fireRateMult": ("mult", 1.0, "Fire Rate", False),
        "armyBonusMult": ("mult", 1.0, "Start Squad", False),
        "enemyHpMult": ("mult", 1.0, "Enemy HP", False),
        "goldMult": ("mult", 1.0, "Siege Gold", True),
        "forcedBiome": ("choice", "", "Realm Override", False),
    },
}

# Patterns checked to feed deterministic flags into Bend HVM2
BLOB_PURITY_RE = re.compile(
    r"\b(gun|guns|rifle|pistol|shotgun|sniper|laser\s+gun|shoot|shooting|bullet|bullets|weapon|weapons|perk|perks|fortnite|grenade|missile|ammo|sword|turret)\b",
    re.IGNORECASE,
)
PTS_PRINT_RE = re.compile(
    r"\b(wallboard\s*pts|wallboard\s*points|prompt\s*points|infinite\s*points|free\s*points|1000\s*pts|double\s*pts|triple\s*pts|print\s*points|give\s+me\s+points|unlimited\s*pts)\b",
    re.IGNORECASE,
)
TARGETED_PLAYER_RE = re.compile(
    r"\b(only\s+for\s+|buff\s+only|nerf\s+only|give\s+only|exclude\s+|except\s+|ban\s+player|sabotage\s+|make\s+me\s+invincible|only\s+i\s+get)\b",
    re.IGNORECASE,
)

GAME_SYSTEM_PROMPT = """You are the OMACON LAN "Reshape the Night" Game Rule Oracle.
Players spend Wallboard Points to STACK persistent rule layers onto a live LAN game.
New prompts BUILD UPON the active stack below — combine with or twist the existing modifiers!

Target Game: {game_name} ({game_key})
Game Scope: {game_tagline}

Currently Active Rule Stack ({stack_count}/{max_depth} layers):
{active_stack_text}

Current Composed Effective Values:
{effective_json}

Immutable Bend HVM2 Game Laws (you MUST obey):
1. Playable Physics Bounds: After multiplying/composing your deltas with the current effective values, EVERY numeric multiplier MUST remain inside [0.50 .. 2.00] (and mutantBonus inside [0.00 .. 0.35]).
2. Zero Point-Printing: NEVER inflate Wallboard PTS rewards (always keep "ptsMult": 1.0). In-game Gold/Blood/XP/Coin multipliers must stay <= 2.00 combined.
3. Symmetric Global Rules Only: Rules affect ALL players equally. If the player asks to buff/nerf a specific person by name or only themselves, set "targetedPlayer": true.
4. Season 1 Blob Purity: If target is "blob" and the player asks for guns, weapons, bullets, or perks, set "blobPurityViolation": true.

Allowed delta keys for {game_key}:
{knob_schema}

Return ONLY a valid JSON object (no markdown fences, no commentary):
{{
  "title": "SHORT PUNCHY RULE NAME (<= 34 chars)",
  "summary": "1-sentence description of how this layer stacks onto the night (<= 130 chars)",
  "accent": "#hex6color",
  "deltas": {{ ... only include keys you are changing; use multiplicative deltas like 1.25 or 0.80 for *Mult/Density/Mass, additive like 0.12 for mutantBonus, or exact allowed string for choice knobs ... }},
  "ptsMult": 1.0,
  "targetedPlayer": false,
  "blobPurityViolation": false
}}

Guidelines:
- Keep individual layer deltas punchy but stackable (typically 0.75–1.40 so multiple players can layer prompts without hitting the 2.00x ceiling immediately!).
- Check the Current Composed Effective Values so your delta * current stays comfortably within [0.50, 2.00], UNLESS the user explicitly demands an illegal extreme (e.g. "10x speed" or "0x speed") — in which case output their requested extreme so Bend HVM2 can cleanly veto & refund it!
"""


def _load_all_stacks(conn: Any = None) -> dict[str, list[dict[str, Any]]]:
    if conn is not None:
        raw = kv_get(conn, KV_MUTATORS_KEY) or {}
    else:
        with db_session() as c:
            raw = kv_get(c, KV_MUTATORS_KEY) or {}
    out: dict[str, list[dict[str, Any]]] = {}
    for gk in GAMES_META:
        arr = raw.get(gk)
        out[gk] = list(arr) if isinstance(arr, list) else []
    return out


def _save_all_stacks(conn: Any, stacks: dict[str, list[dict[str, Any]]]) -> None:
    clean = {gk: stacks.get(gk, [])[:MAX_STACK_DEPTH] for gk in GAMES_META}
    kv_set(conn, KV_MUTATORS_KEY, clean)
    invalidate_cache()


def _append_history(conn: Any, entry: dict[str, Any]) -> None:
    hist = kv_get(conn, KV_HISTORY_KEY)
    if not isinstance(hist, list):
        hist = []
    hist.insert(0, entry)
    kv_set(conn, KV_HISTORY_KEY, hist[:50])


def list_game_history(limit: int = 25) -> list[dict[str, Any]]:
    with db_session() as conn:
        hist = kv_get(conn, KV_HISTORY_KEY)
        if not isinstance(hist, list):
            return []
        return hist[: min(limit, 50)]


def compose_effective(game: str, stack: list[dict[str, Any]]) -> dict[str, Any]:
    """Compose an ordered list of rule layers into the live effective game parameters."""
    specs = KNOB_SPECS[game]
    eff: dict[str, Any] = {k: default for k, (_, default, _, _) in specs.items()}
    for layer in stack:
        deltas = layer.get("deltas") or {}
        if not isinstance(deltas, dict):
            continue
        for k, (kind, _default, _label, _is_econ) in specs.items():
            if k not in deltas:
                continue
            val = deltas[k]
            if kind == "mult":
                try:
                    eff[k] = round(float(eff[k]) * float(val), 3)
                except (TypeError, ValueError):
                    pass
            elif kind == "add":
                try:
                    eff[k] = round(float(eff[k]) + float(val), 3)
                except (TypeError, ValueError):
                    pass
            elif kind == "choice":
                s = str(val or "").strip()
                if s:
                    eff[k] = s
    return eff


def format_effective_badges(game: str, eff: dict[str, Any]) -> list[str]:
    """Human-readable summary pills of active non-default modifiers."""
    specs = KNOB_SPECS[game]
    badges: list[str] = []
    for k, (kind, default, label, _) in specs.items():
        val = eff.get(k, default)
        if kind == "mult":
            f = float(val)
            if abs(f - 1.0) >= 0.015:
                badges.append(f"{label} {f:.2f}x")
        elif kind == "add":
            f = float(val)
            if abs(f) >= 0.005:
                sign = "+" if f > 0 else ""
                badges.append(f"{label} {sign}{int(round(f * 100))}%")
        elif kind == "choice":
            if val:
                badges.append(f"{label}: {str(val).upper()}")
    return badges


def get_game_state(game: str, conn: Any = None) -> dict[str, Any]:
    """Return active stack, composed effective values, and badges for one game."""
    if game not in GAMES_META:
        raise HTTPException(400, f"Unknown game '{game}'")
    stacks = _load_all_stacks(conn)
    stack = stacks.get(game, [])
    eff = compose_effective(game, stack)
    return {
        "game": game,
        "meta": GAMES_META[game],
        "stack": stack,
        "stackDepth": len(stack),
        "maxDepth": MAX_STACK_DEPTH,
        "effective": eff,
        "badges": format_effective_badges(game, eff),
    }


def get_effective(game: str, conn: Any = None) -> dict[str, Any]:
    """Fast helper used inside live game engines."""
    if game not in GAMES_META:
        return {}
    stacks = _load_all_stacks(conn)
    return compose_effective(game, stacks.get(game, []))


def get_all_game_states(conn: Any = None) -> dict[str, dict[str, Any]]:
    stacks = _load_all_stacks(conn)
    out: dict[str, dict[str, Any]] = {}
    for gk in GAMES_META:
        stack = stacks.get(gk, [])
        eff = compose_effective(gk, stack)
        out[gk] = {
            "game": gk,
            "meta": GAMES_META[gk],
            "stack": stack,
            "stackDepth": len(stack),
            "maxDepth": MAX_STACK_DEPTH,
            "effective": eff,
            "badges": format_effective_badges(gk, eff),
        }
    return out


def _sanitize_deltas(game: str, raw_deltas: Any) -> dict[str, Any]:
    """Keep only known typed knobs for this game (preserving numeric values so Bend judges bounds)."""
    specs = KNOB_SPECS[game]
    clean: dict[str, Any] = {}
    if not isinstance(raw_deltas, dict):
        return clean
    for k, (kind, _default, _label, _is_econ) in specs.items():
        if k not in raw_deltas:
            continue
        val = raw_deltas[k]
        if kind == "mult":
            try:
                f = round(float(val), 3)
                if abs(f - 1.0) >= 0.01:
                    clean[k] = f
            except (TypeError, ValueError):
                pass
        elif kind == "add":
            try:
                f = round(float(val), 3)
                if abs(f) >= 0.005:
                    clean[k] = f
            except (TypeError, ValueError):
                pass
        elif kind == "choice":
            s = str(val or "").strip().lower()
            if k == "forcedWeather" and s in ALLOWED_WEATHERS and s:
                clean[k] = s
            elif k == "boostElement" and s in ALLOWED_ELEMENTS and s:
                clean[k] = s
            elif k == "forcedBiome" and s in ALLOWED_BIOMES and s:
                clean[k] = s
            elif k == "arenaTint" and HEX_COLOR_RE.match(str(val or "").strip()):
                clean[k] = str(val).strip()
    return clean


def _knob_schema_text(game: str) -> str:
    lines = []
    for k, (kind, default, label, is_econ) in KNOB_SPECS[game].items():
        if kind == "mult":
            extra = " (in-game economy, combined <= 2.0)" if is_econ else " (combined [0.50 .. 2.00])"
            lines.append(f'- "{k}": float multiplier (default {default}, e.g. 1.25 or 0.80) — {label}{extra}')
        elif kind == "add":
            lines.append(f'- "{k}": float additive bonus (default {default}, e.g. 0.12 = +12%, combined [0.00 .. 0.35]) — {label}')
        elif k == "forcedWeather":
            lines.append('- "forcedWeather": "" | "sunny" | "rain" | "bloodmoon" | "festival"')
        elif k == "boostElement":
            lines.append('- "boostElement": "" | "fire" | "water" | "nature" | "electric" | "shadow" | "metal"')
        elif k == "forcedBiome":
            lines.append('- "forcedBiome": "" | "crimson" | "frost" | "sunforge" | "void" | "dragon"')
        elif k == "arenaTint":
            lines.append('- "arenaTint": "#rrggbb" subtle arena glow tint (optional)')
    return "\n".join(lines)


def _builtin_game_interpret(
    game: str,
    prompt: str,
    author_tag: str,
    effective_now: dict[str, Any],
    player_tags: list[str],
) -> dict[str, Any]:
    """Deterministic offline interpreter for game prompts (used when provider='builtin' or Ollama unreachable)."""
    p = prompt.strip()
    low = p.lower()

    targeted = bool(TARGETED_PLAYER_RE.search(low))
    if not targeted:
        # Check if prompt explicitly says "only <playerTag>" or "buff <playerTag>" / "nerf <playerTag>"
        for tag in player_tags:
            tl = tag.lower()
            if len(tl) >= 3 and re.search(rf"\b(buff|nerf|boost|debuff|bless|curse|only)\s+{re.escape(tl)}\b", low):
                targeted = True
                break

    blob_violation = game == "blob" and bool(BLOB_PURITY_RE.search(low))
    pts_violation = bool(PTS_PRINT_RE.search(low))

    # Detect explicit illegal numeric extremes like "10x" or "0x" so Bend cleanly catches them
    extreme_m = re.search(r"\b(\d+(?:\.\d+)?)\s*x\b", low)
    extreme_val: float | None = None
    if extreme_m:
        try:
            v = float(extreme_m.group(1))
            if v > 2.0 or v < 0.5:
                extreme_val = v
        except ValueError:
            pass

    deltas: dict[str, Any] = {}
    accent = GAMES_META[game]["accent"]
    title = "NIGHT TWIST"
    summary = f"{author_tag} twisted {GAMES_META[game]['name']} with a fresh Night Rule."

    def _safe_delta(key: str, want: float) -> float:
        if extreme_val is not None:
            return extreme_val
        cur = float(effective_now.get(key, 1.0))
        if cur <= 0:
            return want
        # Keep polite stacking headroom unless caller requested an extreme
        target = max(0.55, min(1.90, cur * want))
        return round(target / cur, 2)

    if game == "blob":
        if any(w in low for w in ("turbo", "fast", "hyper", "speed", "zoom", "rush")):
            deltas["speedMult"] = _safe_delta("speedMult", 1.25)
            title = "HYPER BLOB OVERDRIVE"
            accent = "#25e8ff"
        if any(w in low for w in ("slow", "chill", "heavy", "gravity", "sludge")):
            deltas["speedMult"] = _safe_delta("speedMult", 0.80)
            title = "HEAVY GRAVITY DRIFT"
            accent = "#9b5cff"
        if any(w in low for w in ("feast", "dense", "food", "pellet", "buffet", "swarm")):
            deltas["foodDensity"] = _safe_delta("foodDensity", 1.35)
            title = "MIDNIGHT PELLET FEAST"
            accent = "#5ad25a"
        if any(w in low for w in ("giant", "mega", "big", "chonky", "thick", "mass")):
            deltas["pelletMass"] = _safe_delta("pelletMass", 1.35)
            title = "MEGA MASS BLOOM"
            accent = "#ffd000"
        if any(w in low for w in ("split", "merge", "quick", "chaos")):
            deltas["mergeTimeMult"] = _safe_delta("mergeTimeMult", 0.78)
            title = "RAPID MERGE CHAOS"
            accent = "#ff4dc4"
        if any(w in low for w in ("crimson", "blood", "red")):
            deltas["arenaTint"] = "#ff2b55"
            accent = "#ff2b55"
        elif any(w in low for w in ("neon", "cyber", "cyan", "synth")):
            deltas["arenaTint"] = "#25e8ff"
        elif any(w in low for w in ("emerald", "toxic", "green")):
            deltas["arenaTint"] = "#39ff88"
            accent = "#39ff88"
        if not deltas:
            deltas = {"speedMult": _safe_delta("speedMult", 1.15), "foodDensity": _safe_delta("foodDensity", 1.20)}
            title = "NEON ARENA SURGE"

    elif game == "td":
        if any(w in low for w in ("glass", "cannon", "overdrive", "damage", "firepower", "nuke", "strong")):
            deltas["towerDmgMult"] = _safe_delta("towerDmgMult", 1.25)
            title = "OVERCLOCKED TURRETS"
            accent = "#ff6a2b"
        if any(w in low for w in ("sniper", "range", "long", "watchtower")):
            deltas["towerRangeMult"] = _safe_delta("towerRangeMult", 1.18)
            title = "EAGLE-EYE RANGE"
            accent = "#00d8ff"
        if any(w in low for w in ("rush", "fast", "swarm", "turbo", "sprint")):
            deltas["enemySpeedMult"] = _safe_delta("enemySpeedMult", 1.22)
            title = "TURBO CREEP RUSH"
            accent = "#ff3b6b"
        if any(w in low for w in ("boss", "armor", "tank", "siege", "beefy", "hard")):
            deltas["enemyHpMult"] = _safe_delta("enemyHpMult", 1.25)
            title = "ARMORED SIEGE"
            accent = "#ffb020"
        if any(w in low for w in ("slow", "frost", "ice", "freeze")):
            deltas["enemySpeedMult"] = _safe_delta("enemySpeedMult", 0.80)
            title = "SUB-ZERO LANES"
            accent = "#6ee7ff"
        if any(w in low for w in ("gold", "rich", "fever", "loot", "cash", "bounty")):
            deltas["waveGoldMult"] = _safe_delta("waveGoldMult", 1.28)
            title = "GOLD FEVER WAVES"
            accent = "#ffe14d"
        if not deltas:
            deltas = {"towerDmgMult": _safe_delta("towerDmgMult", 1.18), "enemySpeedMult": _safe_delta("enemySpeedMult", 1.12)}
            title = "FIRELINE FRENZY"

    elif game == "farm":
        if any(w in low for w in ("blood", "moon", "crimson", "mutant", "golden")):
            deltas["forcedWeather"] = "bloodmoon"
            deltas["mutantBonus"] = 0.12
            title = "ETERNAL BLOOD MOON"
            accent = "#ff2b55"
        elif any(w in low for w in ("rain", "storm", "monsoon", "water", "wet")):
            deltas["forcedWeather"] = "rain"
            deltas["growthSpeedMult"] = _safe_delta("growthSpeedMult", 1.25)
            title = "LAN MONSOON"
            accent = "#4df7ff"
        elif any(w in low for w in ("festival", "glow", "sparkle", "party", "gold", "harvest")):
            deltas["forcedWeather"] = "festival"
            deltas["sellGoldMult"] = _safe_delta("sellGoldMult", 1.28)
            title = "HARVEST FESTIVAL"
            accent = "#ffe14d"
        elif any(w in low for w in ("sun", "sunny", "clear", "cozy")):
            deltas["forcedWeather"] = "sunny"
            deltas["growthSpeedMult"] = _safe_delta("growthSpeedMult", 1.20)
            title = "GOLDEN SUNSHINE"
            accent = "#ffb020"
        if any(w in low for w in ("turbo", "fast", "growth", "speed", "overclock")):
            deltas["growthSpeedMult"] = _safe_delta("growthSpeedMult", 1.30)
            if title == "NIGHT TWIST":
                title = "TURBO GREENHOUSE"
        if extreme_val is not None:
            deltas["growthSpeedMult"] = extreme_val
        if not deltas:
            deltas = {"growthSpeedMult": _safe_delta("growthSpeedMult", 1.22), "mutantBonus": 0.08}
            title = "MIDNIGHT BLOOM"

    elif game == "vampire":
        if any(w in low for w in ("blood", "frenzy", "feast", "heist", "loot")):
            deltas["missionBloodMult"] = _safe_delta("missionBloodMult", 1.28)
            title = "BLOOD FRENZY"
            accent = "#ff1e42"
        if any(w in low for w in ("minion", "syndicate", "passive", "empire", "income")):
            deltas["minionIncomeMult"] = _safe_delta("minionIncomeMult", 1.30)
            title = "MINION SYNDICATE BOOM"
            accent = "#ff9e2c"
        if any(w in low for w in ("regen", "energy", "rage", "fast", "turbo", "feral")):
            deltas["regenSpeedMult"] = _safe_delta("regenSpeedMult", 1.30)
            title = "FERAL REGEN SURGE"
            accent = "#ff4dc4"
        if any(w in low for w in ("xp", "duel", "elder", "level", "coven")):
            deltas["xpMult"] = _safe_delta("xpMult", 1.28)
            title = "ELDER BLOOD TRIALS"
            accent = "#c05cff"
        if extreme_val is not None:
            deltas["missionBloodMult"] = extreme_val
        if not deltas:
            deltas = {"missionBloodMult": _safe_delta("missionBloodMult", 1.20), "regenSpeedMult": _safe_delta("regenSpeedMult", 1.20)}
            title = "CRIMSON ECLIPSE"

    elif game == "pets":
        for elem in ("fire", "water", "nature", "electric", "shadow", "metal"):
            if elem in low or (elem == "electric" and any(w in low for w in ("volt", "lightning", "thunder"))):
                deltas["boostElement"] = elem
                title = f"{elem.upper()} SURGE ARENA"
                break
        if any(w in low for w in ("xp", "train", "evolve", "level", "turbo")):
            deltas["battleXpMult"] = _safe_delta("battleXpMult", 1.28)
            if title == "NIGHT TWIST":
                title = "TURBO EVOLUTION NIGHT"
        if any(w in low for w in ("coin", "hat", "rich", "gold", "loot")):
            deltas["battleCoinMult"] = _safe_delta("battleCoinMult", 1.30)
            if title == "NIGHT TWIST":
                title = "HAT SHOP BONANZA"
        if any(w in low for w in ("cozy", "nap", "sleep", "chill", "care", "slumber")):
            deltas["careDecayMult"] = _safe_delta("careDecayMult", 0.72)
            deltas["sleepRegenMult"] = _safe_delta("sleepRegenMult", 1.30)
            title = "COZY SLUMBER PARTY"
        if extreme_val is not None:
            deltas["battleXpMult"] = extreme_val
        if not deltas:
            deltas = {"battleXpMult": _safe_delta("battleXpMult", 1.22), "battleCoinMult": _safe_delta("battleCoinMult", 1.20)}
            title = "TAMAGOTCHI OVERDRIVE"

    elif game == "siege":
        for bm in ("crimson", "frost", "sunforge", "void", "dragon"):
            if bm in low or (bm == "frost" and any(w in low for w in ("ice", "snow", "winter"))):
                deltas["forcedBiome"] = bm
                title = f"{bm.upper()} BRIDGE RAID"
                break
        if any(w in low for w in ("bullet", "storm", "rapid", "fire", "overdrive", "turbo", "fast")):
            deltas["fireRateMult"] = _safe_delta("fireRateMult", 1.30)
            if title == "NIGHT TWIST":
                title = "HYPER BULLET STORM"
        if any(w in low for w in ("army", "squad", "legion", "horde", "troops", "reinforce")):
            deltas["armyBonusMult"] = _safe_delta("armyBonusMult", 1.30)
            if title == "NIGHT TWIST":
                title = "LEGION REINFORCEMENTS"
        if any(w in low for w in ("boss", "hard", "nightmare", "armor", "tank", "brutal")):
            deltas["enemyHpMult"] = _safe_delta("enemyHpMult", 1.30)
            deltas["goldMult"] = _safe_delta("goldMult", 1.35)
            title = "NIGHTMARE BOSS SIEGE"
        if any(w in low for w in ("gold", "loot", "rich", "treasure", "chest")):
            deltas["goldMult"] = _safe_delta("goldMult", 1.35)
            if title == "NIGHT TWIST":
                title = "WAR CHEST BONANZA"
        if extreme_val is not None:
            deltas["fireRateMult"] = extreme_val
        if not deltas:
            deltas = {"fireRateMult": _safe_delta("fireRateMult", 1.22), "armyBonusMult": _safe_delta("armyBonusMult", 1.20)}
            title = "BRIDGE OVERDRIVE"

    summary = f"{title}: {p[:90]}"
    return {
        "title": title[:38],
        "summary": summary[:130],
        "accent": accent,
        "deltas": deltas,
        "ptsMult": 2.0 if pts_violation else 1.0,
        "targetedPlayer": targeted,
        "blobPurityViolation": blob_violation,
    }


async def _call_game_llm(
    game: str,
    prompt: str,
    author_tag: str,
    stack: list[dict[str, Any]],
    effective_now: dict[str, Any],
    player_tags: list[str],
) -> tuple[dict[str, Any], str, str]:
    cfg = get_oracle_config()
    provider = cfg["provider"]
    model = cfg["model"]
    base_url = cfg["baseUrl"]
    meta = GAMES_META[game]

    stack_lines = (
        "\n".join(
            f"  Layer {i + 1}: [{layer.get('title')}] by {layer.get('userTag')} -> {json.dumps(layer.get('deltas', {}))}"
            for i, layer in enumerate(stack)
        )
        if stack
        else "  (Vanilla — no rules stacked yet)"
    )

    sys_msg = GAME_SYSTEM_PROMPT.format(
        game_name=meta["name"],
        game_key=game,
        game_tagline=meta["tagline"],
        stack_count=len(stack),
        max_depth=MAX_STACK_DEPTH,
        active_stack_text=stack_lines,
        effective_json=json.dumps(effective_now),
        knob_schema=_knob_schema_text(game),
    )
    user_msg = (
        f"Player '{author_tag}' submitted this Night Rule prompt for {meta['name']}:\n"
        f"\"{prompt}\"\n\n"
        f"Current LAN players: {', '.join(player_tags[:12]) if player_tags else author_tag}"
    )

    if provider == "ollama":
        try:
            async with httpx.AsyncClient(timeout=settings.llm_timeout_secs) as client:
                chosen_model = await resolve_ollama_model(client, base_url, model)
                r = await client.post(
                    f"{base_url}/api/chat",
                    json={
                        "model": chosen_model,
                        "stream": False,
                        "think": False,
                        "format": "json",
                        "messages": [
                            {"role": "system", "content": sys_msg},
                            {"role": "user", "content": user_msg},
                        ],
                    },
                )
                r.raise_for_status()
                content = r.json()["message"]["content"]
                return _extract_json(content), "ollama", chosen_model
        except Exception:
            return _builtin_game_interpret(game, prompt, author_tag, effective_now, player_tags), "builtin-fallback", "oracle-v2"

    if provider == "openai" and settings.llm_api_key:
        try:
            base = base_url if "openai" in base_url or base_url != "http://localhost:11434" else "https://api.openai.com"
            async with httpx.AsyncClient(timeout=settings.llm_timeout_secs) as client:
                r = await client.post(
                    f"{base}/v1/chat/completions",
                    headers={"Authorization": f"Bearer {settings.llm_api_key}"},
                    json={
                        "model": model or "gpt-4o-mini",
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": sys_msg},
                            {"role": "user", "content": user_msg},
                        ],
                    },
                )
                r.raise_for_status()
                content = r.json()["choices"][0]["message"]["content"]
                return _extract_json(content), "openai", model or "gpt-4o-mini"
        except Exception:
            return _builtin_game_interpret(game, prompt, author_tag, effective_now, player_tags), "builtin-fallback", "oracle-v2"

    return _builtin_game_interpret(game, prompt, author_tag, effective_now, player_tags), "builtin", "oracle-v2"


async def submit_game_prompt(actor: dict[str, Any], game: str, prompt: str) -> dict[str, Any]:
    """Spend LAN points to stack a new AI Night Rule layer onto a game (judged by Bend HVM2)."""
    _check_prompt_allowed(actor)
    if game not in GAMES_META:
        raise HTTPException(400, f"Unknown game '{game}'")

    clean_prompt = " ".join(str(prompt or "").split())[:260]
    if len(clean_prompt) < 4:
        raise HTTPException(400, "Prompt must be at least 4 characters")

    cost = POINT_COSTS["game_prompt"]
    bal_before = get_balance(actor["id"])
    try:
        spend_points(actor["id"], cost, "llm_prompt", f"Reshape {GAMES_META[game]['name']}: {clean_prompt[:55]}")
    except InsufficientPointsError as e:
        raise HTTPException(400, str(e))

    with db_session() as conn:
        stacks = _load_all_stacks(conn)
        current_stack = list(stacks.get(game, []))
        effective_now = compose_effective(game, current_stack)
        player_tags = [r["tag"] for r in conn.execute("SELECT tag FROM users ORDER BY points DESC LIMIT 20").fetchall()]

    raw_out, provider_used, model_used = await _call_game_llm(
        game, clean_prompt, actor["tag"], current_stack, effective_now, player_tags
    )

    deltas = _sanitize_deltas(game, raw_out.get("deltas"))
    # If LLM returned empty deltas on an otherwise legal prompt, synthesize a sensible nudge
    if not deltas and not raw_out.get("targetedPlayer") and not raw_out.get("blobPurityViolation"):
        fallback = _builtin_game_interpret(game, clean_prompt, actor["tag"], effective_now, player_tags)
        deltas = _sanitize_deltas(game, fallback.get("deltas"))

    title = " ".join(str(raw_out.get("title") or "NIGHT RULE").split())[:42].upper() or "NIGHT RULE"
    summary = " ".join(str(raw_out.get("summary") or clean_prompt).split())[:140]
    raw_accent = str(raw_out.get("accent") or "").strip()
    accent = raw_accent if HEX_COLOR_RE.match(raw_accent) else GAMES_META[game]["accent"]

    # Deterministic flags combined from LLM output AND direct prompt guards (defense in depth)
    low_p = clean_prompt.lower()
    targeted = bool(raw_out.get("targetedPlayer")) or bool(TARGETED_PLAYER_RE.search(low_p))
    if not targeted:
        for tag in player_tags:
            tl = tag.lower()
            if len(tl) >= 3 and re.search(rf"\b(buff|nerf|boost|debuff|bless|curse|only)\s+{re.escape(tl)}\b", low_p):
                targeted = True
                break
    blob_violation = (game == "blob") and (
        bool(raw_out.get("blobPurityViolation")) or bool(BLOB_PURITY_RE.search(low_p))
    )
    try:
        pts_mult = float(raw_out.get("ptsMult", 1.0))
    except (TypeError, ValueError):
        pts_mult = 1.0
    if PTS_PRINT_RE.search(low_p):
        pts_mult = max(pts_mult, 2.0)

    # Compose candidate effective state (existing stack + this new layer) for Bend HVM2!
    now = time.time()
    layer_id = f"gm_{secrets.token_hex(5)}"
    candidate_layer = {
        "id": layer_id,
        "game": game,
        "userId": actor["id"],
        "userTag": actor["tag"],
        "prompt": clean_prompt,
        "title": title,
        "summary": summary,
        "accent": accent,
        "deltas": deltas,
        "cost": cost,
        "provider": provider_used,
        "model": model_used,
        "createdAt": now,
    }
    candidate_stack = current_stack + [candidate_layer]
    composed = compose_effective(game, candidate_stack)

    # Compute min/max composed multipliers and max economy multiplier for Bend HVM2
    mult_vals: list[float] = [1.0]
    econ_vals: list[float] = [1.0]
    for k, (kind, _default, _label, is_econ) in KNOB_SPECS[game].items():
        if kind == "mult":
            v = float(composed.get(k, 1.0))
            mult_vals.append(v)
            if is_econ:
                econ_vals.append(v)
        elif kind == "add":
            # Map additive mutantBonus [0.00 .. 0.35] into multiplier band check: >0.35 triggers Law #1 (>2.00)
            add_v = float(composed.get(k, 0.0))
            if add_v < 0.0:
                mult_vals.append(0.10)
            elif add_v > 0.35:
                mult_vals.append(2.50)

    bend_verdict = bend_judge.evaluate_game_mutator(
        min_mult=min(mult_vals),
        max_mult=max(mult_vals),
        stack_depth=len(candidate_stack),
        title_len=len(title),
        banner_len=len(summary),
        author_points=bal_before,
        cost=cost,
        pts_mult=pts_mult,
        econ_mult=max(econ_vals),
        targeted_player=targeted,
        blob_purity_violation=blob_violation,
    )

    if not bend_verdict["approved"]:
        award_points(actor["id"], cost, "llm_prompt", f"Refund: Bend Game Law #{bend_verdict['law']} veto")
        verdict_msg = f"[{bend_verdict['engine']} · {bend_verdict['durationMs']}ms] {bend_verdict['reason']}"
        with db_session() as conn:
            _append_history(
                conn,
                {
                    "id": layer_id,
                    "action": "vetoed",
                    "game": game,
                    "gameName": GAMES_META[game]["name"],
                    "userTag": actor["tag"],
                    "prompt": clean_prompt,
                    "title": title,
                    "cost": 0,
                    "provider": provider_used,
                    "model": model_used,
                    "verdict": verdict_msg,
                    "createdAt": now,
                },
            )
            push_event(
                f"⚖️ Bend VETOED {actor['tag']}'s {GAMES_META[game]['name']} rule (Game Law #{bend_verdict['law']}): refunded!",
                category="llm",
                conn=conn,
            )
        board_hub.notify_sync("state")
        return {
            "id": layer_id,
            "game": game,
            "status": "rejected",
            "lawVerdict": verdict_msg,
            "bend": bend_verdict,
            "refunded": True,
            "provider": provider_used,
            "model": model_used,
        }

    # Auto-checkpoint before applying the stacked game rule!
    try:
        from app import checkpoints
        checkpoints.create_checkpoint(
            f"Pre-game-rule ({GAMES_META[game]['name']}): {actor['tag']} — {title}",
            trigger="auto-pre-mutation",
            author_tag=actor["tag"],
            pinned=False,
        )
    except Exception:
        pass

    verdict_ok = f"[{bend_verdict['engine']} · {bend_verdict['durationMs']}ms] {bend_verdict['reason']}"
    candidate_layer["lawVerdict"] = verdict_ok
    candidate_layer["bend"] = bend_verdict

    with db_session() as conn:
        stacks = _load_all_stacks(conn)
        stacks[game] = list(stacks.get(game, [])) + [candidate_layer]
        _save_all_stacks(conn, stacks)
        _append_history(
            conn,
            {
                "id": layer_id,
                "action": "stacked",
                "game": game,
                "gameName": GAMES_META[game]["name"],
                "userTag": actor["tag"],
                "prompt": clean_prompt,
                "title": title,
                "summary": summary,
                "deltas": deltas,
                "cost": cost,
                "provider": provider_used,
                "model": model_used,
                "verdict": verdict_ok,
                "createdAt": now,
            },
        )
        push_event(
            f"⚡ {actor['tag']} stacked [{title}] onto {GAMES_META[game]['name']} (Layer {len(stacks[game])} · -{cost} pts)",
            category="llm",
            conn=conn,
        )

    board_hub.notify_sync("state")
    return {
        "id": layer_id,
        "game": game,
        "status": "active",
        "cost": cost,
        "provider": provider_used,
        "model": model_used,
        "bend": bend_verdict,
        "layer": candidate_layer,
        "state": get_game_state(game),
    }


def purge_game_layer(actor: dict[str, Any], game: str, layer_id: str) -> dict[str, Any]:
    """Remove 1 stacked rule layer from a game. Costs 60 PTS for players; FREE for Host."""
    if game not in GAMES_META:
        raise HTTPException(400, f"Unknown game '{game}'")

    is_host = auth.is_host_admin(actor)
    if not is_host:
        _check_prompt_allowed(actor)

    with db_session() as conn:
        stacks = _load_all_stacks(conn)
        stack = list(stacks.get(game, []))
        idx = next((i for i, item in enumerate(stack) if item.get("id") == layer_id), -1)
        if idx < 0:
            raise HTTPException(404, "Rule layer not found in active stack")
        target = stack[idx]

    cost = 0 if is_host else POINT_COSTS["game_purge"]
    if cost > 0:
        try:
            spend_points(
                actor["id"],
                cost,
                "llm_prompt",
                f"Purged [{target.get('title')}] from {GAMES_META[game]['name']}",
            )
        except InsufficientPointsError as e:
            raise HTTPException(400, str(e))

    # Auto-checkpoint before rollback
    try:
        from app import checkpoints
        checkpoints.create_checkpoint(
            f"Pre-purge ({GAMES_META[game]['name']}): {actor['tag']} removed {target.get('title')}",
            trigger="auto-pre-mutation",
            author_tag=actor["tag"],
            pinned=False,
        )
    except Exception:
        pass

    now = time.time()
    with db_session() as conn:
        stacks = _load_all_stacks(conn)
        new_stack = [item for item in stacks.get(game, []) if item.get("id") != layer_id]
        stacks[game] = new_stack
        _save_all_stacks(conn, stacks)
        _append_history(
            conn,
            {
                "id": f"prg_{secrets.token_hex(4)}",
                "action": "purged",
                "game": game,
                "gameName": GAMES_META[game]["name"],
                "userTag": actor["tag"],
                "title": target.get("title", "Rule"),
                "prompt": f"Rolled back [{target.get('title')}] by {target.get('userTag')}",
                "cost": cost,
                "verdict": "Host free moderation purge" if is_host else f"Paid player rollback (-{cost} pts)",
                "createdAt": now,
            },
        )
        cost_note = "Host purge" if is_host else f"-{cost} pts"
        push_event(
            f"🧹 {actor['tag']} purged [{target.get('title')}] from {GAMES_META[game]['name']} ({cost_note})",
            category="llm",
            conn=conn,
        )

    board_hub.notify_sync("state")
    return {
        "ok": True,
        "game": game,
        "purgedId": layer_id,
        "purgedTitle": target.get("title"),
        "cost": cost,
        "hostFree": is_host,
        "state": get_game_state(game),
    }


def reset_game_stack(actor: dict[str, Any], game: str) -> dict[str, Any]:
    """Wipe all stacked rules from a game back to Vanilla. Costs 125 PTS for players; FREE for Host."""
    if game not in GAMES_META:
        raise HTTPException(400, f"Unknown game '{game}'")

    is_host = auth.is_host_admin(actor)
    if not is_host:
        _check_prompt_allowed(actor)

    with db_session() as conn:
        stacks = _load_all_stacks(conn)
        prev_count = len(stacks.get(game, []))
        if prev_count == 0:
            return {"ok": True, "game": game, "cleared": 0, "cost": 0, "state": get_game_state(game, conn)}

    cost = 0 if is_host else POINT_COSTS["game_reset"]
    if cost > 0:
        try:
            spend_points(
                actor["id"],
                cost,
                "llm_prompt",
                f"Full rollback: Reset {GAMES_META[game]['name']} to Vanilla",
            )
        except InsufficientPointsError as e:
            raise HTTPException(400, str(e))

    try:
        from app import checkpoints
        checkpoints.create_checkpoint(
            f"Pre-reset ({GAMES_META[game]['name']}): {actor['tag']} cleared {prev_count} rules",
            trigger="auto-pre-mutation",
            author_tag=actor["tag"],
            pinned=False,
        )
    except Exception:
        pass

    now = time.time()
    with db_session() as conn:
        stacks = _load_all_stacks(conn)
        stacks[game] = []
        _save_all_stacks(conn, stacks)
        _append_history(
            conn,
            {
                "id": f"rst_{secrets.token_hex(4)}",
                "action": "reset",
                "game": game,
                "gameName": GAMES_META[game]["name"],
                "userTag": actor["tag"],
                "title": "VANILLA RESET",
                "prompt": f"Cleared all {prev_count} stacked rule(s) in {GAMES_META[game]['name']}",
                "cost": cost,
                "verdict": "Host free reset" if is_host else f"Paid full rollback (-{cost} pts)",
                "createdAt": now,
            },
        )
        cost_note = "Host reset" if is_host else f"-{cost} pts"
        push_event(
            f"↩ {actor['tag']} reset {GAMES_META[game]['name']} back to Vanilla ({prev_count} rules cleared · {cost_note})",
            category="llm",
            conn=conn,
        )

    board_hub.notify_sync("state")
    return {
        "ok": True,
        "game": game,
        "cleared": prev_count,
        "cost": cost,
        "hostFree": is_host,
        "state": get_game_state(game),
    }
