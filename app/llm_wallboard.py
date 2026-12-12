"""LLM Wallboard Vibe Engine & Point Shop.

Users spend unified LAN Points to submit natural-language prompts that mutate the live TV
wallboard's colors, visual effects, headline, marquee banner, and scoped CSS — strictly
sanitized against XSS and checked against the active Laws of the Wallboard!
"""
import json
import re
import secrets
import time
from typing import Any

import httpx
from fastapi import HTTPException

from app import bend_judge
from app.board import push_event
from app.config import normalize_ollama_url, settings
from app.db import db_session, kv_get, kv_set
from app.economy import POINT_COSTS, InsufficientPointsError, award_points, get_balance, spend_points
from app.laws import laws_prompt_text
from app.ws_bridge import board_hub

ALLOWED_EFFECTS = {
    "none", "confetti", "snow", "fire", "matrix", "stars",
    "blood-rain", "disco", "vhs", "petals", "lightning",
}
ALLOWED_SKINS = {"", "neon-barn", "synthwave", "terminal"}
ALLOWED_CSS_VARS = {
    "--bg", "--text", "--muted", "--accent", "--accent2",
    "--neon1", "--neon2", "--panel-border", "--radius",
}

COLOR_OR_UNIT_RE = re.compile(
    r"^(#[0-9a-fA-F]{3,8}|rgba?\(\s*\d+\s*,\s*\d+\s*,\s*\d+(?:\s*,\s*[\d.]+)?\s*\)|\d{1,2}px)$"
)
FORBIDDEN_CSS_RE = re.compile(
    r"(url\s*\(|@import|expression\s*\(|javascript:|behavior\s*:|display\s*:\s*none|"
    r"visibility\s*:\s*hidden|opacity\s*:\s*0(?:\D|$)|<|>|script|position\s*:\s*fixed)",
    re.IGNORECASE,
)

# Built-in curated vibe presets (also powers the Point Shop & offline fallback)
PRESET_VIBES: dict[str, dict[str, Any]] = {
    "retro-arcade": {
        "name": "🕹️ Retro Arcade",
        "mood": "ARCADE OVERDRIVE",
        "theme": "synthwave",
        "cssVars": {"--accent": "#ff2bd6", "--accent2": "#ffe14d", "--panel-border": "#ff2bd6", "--bg": "#120326"},
        "effect": "stars",
        "banner": "INSERT COIN TO CONTINUE · HIGH SCORES ON THE LINE",
        "summary": "Switched the board into 80s neon arcade cabinet mode with starfield particles.",
    },
    "blood-moon": {
        "name": "🩸 Blood Moon",
        "mood": "BLOOD MOON RISING",
        "theme": "neon-barn",
        "cssVars": {"--bg": "#120307", "--accent": "#ff1e42", "--accent2": "#ff9e2c", "--panel-border": "#ff1e42", "--neon1": "#ff1e42"},
        "effect": "blood-rain",
        "banner": "THE BLOOD MOON RISES · VAMPIRE COVEN HUNTING HOUR",
        "summary": "Crimson moonlight and falling crimson rain across the wallboard.",
    },
    "matrix-breach": {
        "name": "💻 Matrix Breach",
        "mood": "MAINFRAME BREACH",
        "theme": "terminal",
        "cssVars": {"--bg": "#010a02", "--accent": "#00ff66", "--accent2": "#aaffcc", "--panel-border": "#00cc55"},
        "effect": "matrix",
        "banner": "SYSTEM OVERRIDE DETECTED · FOLLOW THE WHITE RABBIT",
        "summary": "Matrix green terminal takeover with cascading digital rain.",
    },
    "inferno": {
        "name": "🔥 Disco Inferno",
        "mood": "MAXIMUM HEAT",
        "theme": "neon-barn",
        "cssVars": {"--bg": "#160702", "--accent": "#ff6a00", "--accent2": "#ffd000", "--panel-border": "#ff5500"},
        "effect": "fire",
        "banner": "THE BOARD IS ON FIRE · SOMEONE CALL THE FIRE MARSHAL",
        "summary": "Blazing embers and molten orange accents across the TV.",
    },
    "haunted-vhs": {
        "name": "📼 Haunted VHS",
        "mood": "CURSED TAPE 1994",
        "theme": "neon-barn",
        "cssVars": {"--bg": "#08060e", "--accent": "#c05cff", "--accent2": "#4df7ff", "--panel-border": "#a044ff"},
        "effect": "vhs",
        "banner": "PLAY ▶ SP 03:14:09 · DO NOT TURN OFF THE TELEVISION",
        "summary": "Analog VHS scanline distortion with eerie violet-cyan phosphor glow.",
    },
    "party-disco": {
        "name": "🪩 Party Disco",
        "mood": "LAN PARTY HYPERMODE",
        "theme": "synthwave",
        "cssVars": {"--bg": "#13062b", "--accent": "#00f0ff", "--accent2": "#ff44cc", "--panel-border": "#00f0ff"},
        "effect": "disco",
        "banner": "DANCE FLOOR OPEN · HYDRATE AND DOMINATE",
        "summary": "Full disco strobe aura and party energy on the big screen!",
    },
    "winter-chill": {
        "name": "❄️ Cozy Frost",
        "mood": "ARCTIC CHILL",
        "theme": "neon-barn",
        "cssVars": {"--bg": "#04101c", "--accent": "#6ee7ff", "--accent2": "#d8f8ff", "--panel-border": "#6ee7ff"},
        "effect": "snow",
        "banner": "SUB-ZERO COOLING ENGAGED · CHILL VIBES ONLY",
        "summary": "Gentle falling snow and crisp icy-blue panel borders.",
    },
    "sakura-zen": {
        "name": "🌸 Sakura Zen",
        "mood": "CHERRY BLOSSOM",
        "theme": "neon-barn",
        "cssVars": {"--bg": "#140912", "--accent": "#ff85c0", "--accent2": "#ffd6e7", "--panel-border": "#ff85c0"},
        "effect": "petals",
        "banner": "INNER PEACE BETWEEN FRAGS · PETALS DRIFTING",
        "summary": "Soft sakura blossoms drifting across a plum-pink nocturnal wallboard.",
    },
}

SYSTEM_PROMPT = """You are the OMACON LAN Wallboard Oracle. Players at a friendly LAN party spend points to prompt you to restyle and customize the big 1920x1080 TV wallboard.

You MUST obey the active Laws of the Wallboard below:
{laws}

Return ONLY a valid JSON object matching this exact schema (no markdown fences, no commentary):
{{
  "lawCompliant": true,
  "lawVerdict": "Short 1-sentence note confirming compliance (or witty refusal citing which Law was violated).",
  "mood": "SHORT 2-4 WORD VIBE BADGE",
  "summary": "1-sentence description of what you changed on the wallboard.",
  "theme": "" | "neon-barn" | "synthwave" | "terminal",
  "cssVars": {{
    "--bg": "#hex",
    "--accent": "#hex",
    "--accent2": "#hex",
    "--panel-border": "#hex",
    "--text": "#hex"
  }},
  "effect": "none" | "confetti" | "snow" | "fire" | "matrix" | "stars" | "blood-rain" | "disco" | "vhs" | "petals" | "lightning",
  "headline": "",
  "subtitle": "OPTIONAL SHORT SUBTITLE (<=55 chars)",
  "banner": "OPTIONAL SCROLLING MARQUEE TEXT (<=130 chars)",
  "spotlight": "OPTIONAL DRAMATIC CALLOUT BANNER (<=90 chars)"
}}

Guidelines:
- Always keep high contrast so the TV stays readable from across the room (Law #1).
- NEVER modify the "OMACON LAN" title or header bar (Law #4): always keep "headline": "" and put player shoutouts in "banner" or "spotlight".
- Be creative, funny, and match the player's prompt closely!
- If the prompt explicitly tries to break Law #1 (hide the leaderboard / make text unreadable) or Law #4 (rename "OMACON LAN" / alter the header bar), set "lawCompliant": false and explain in "lawVerdict".
"""


def sanitize_payload(raw: dict[str, Any]) -> dict[str, Any]:
    """Strictly sanitize LLM output so it can NEVER execute JS or break TV readability."""
    theme = str(raw.get("theme") or "").strip()
    if theme not in ALLOWED_SKINS:
        theme = ""

    effect = str(raw.get("effect") or "none").strip().lower()
    if effect not in ALLOWED_EFFECTS:
        effect = "none"

    css_vars: dict[str, str] = {}
    raw_vars = raw.get("cssVars")
    if isinstance(raw_vars, dict):
        for k, v in raw_vars.items():
            if k in ALLOWED_CSS_VARS and isinstance(v, str) and COLOR_OR_UNIT_RE.match(v.strip()):
                css_vars[k] = v.strip()

    custom_css = str(raw.get("customCss") or "").strip()[:500]
    if custom_css and FORBIDDEN_CSS_RE.search(custom_css):
        custom_css = ""

    def _txt(key: str, limit: int) -> str:
        val = " ".join(str(raw.get(key) or "").split())
        return val[:limit]

    return {
        "lawCompliant": bool(raw.get("lawCompliant", True)),
        "lawVerdict": _txt("lawVerdict", 180) or "Complies with all Laws of the Wallboard.",
        "mood": _txt("mood", 36).upper() or "ORACLE VIBE",
        "summary": _txt("summary", 180) or "Wallboard remixed by the Oracle.",
        "theme": theme,
        "cssVars": css_vars,
        "customCss": custom_css,
        "effect": effect,
        "headline": "",  # Locked by Immutable Bend Law #4 (OMACON LAN title cannot change)
        "subtitle": _txt("subtitle", 60),
        "banner": _txt("banner", 140),
        "spotlight": _txt("spotlight", 100),
    }


def _builtin_interpret(prompt: str, author_tag: str) -> dict[str, Any]:
    """Smart offline prompt interpreter so LLM Wallboard Prompts work 100% out of the box."""
    p = prompt.strip()
    low = p.lower()

    # Check obvious Law #1 violations (hiding leaderboard / breaking board -> triggers Bend Law #1)
    if any(w in low for w in ("hide leaderboard", "delete leaderboard", "blank screen", "make text invisible", "black text on black")):
        return {
            "lawCompliant": False,
            "lawVerdict": "Vetoed under Law #1 (Keep the Board Readable)! Points refunded.",
            "mood": "VETOED",
            "summary": "Rejected for violating Law #1.",
            "customCss": "body { display: none; }",
        }

    # Keyword-based vibe synthesis
    effect = "confetti"
    theme = ""
    css_vars: dict[str, str] = {}
    mood = "CUSTOM VIBE"

    if any(w in low for w in ("vhs", "haunted", "spooky", "ghost", "cursed", "horror", "skull")):
        effect, theme, mood = "vhs", "neon-barn", "HAUNTED VHS"
        css_vars = {"--bg": "#090512", "--accent": "#c05cff", "--accent2": "#4df7ff", "--panel-border": "#a044ff"}
    elif any(w in low for w in ("blood", "vampire", "crimson", "goth", "dracula", "red")):
        effect, theme, mood = "blood-rain", "neon-barn", "BLOOD REIGN"
        css_vars = {"--bg": "#140307", "--accent": "#ff1e42", "--accent2": "#ff9e2c", "--panel-border": "#ff1e42"}
    elif any(w in low for w in ("matrix", "hacker", "terminal", "green", "code", "cyber")):
        effect, theme, mood = "matrix", "terminal", "CYBER BREACH"
        css_vars = {"--bg": "#010b02", "--accent": "#00ff66", "--accent2": "#b8ffcb", "--panel-border": "#00cc55"}
    elif any(w in low for w in ("fire", "flame", "lava", "hell", "inferno", "burn", "hot")):
        effect, theme, mood = "fire", "neon-barn", "INFERNO MODE"
        css_vars = {"--bg": "#160602", "--accent": "#ff6a00", "--accent2": "#ffd000", "--panel-border": "#ff5500"}
    elif any(w in low for w in ("snow", "ice", "winter", "frost", "cold", "chill", "blue")):
        effect, theme, mood = "snow", "neon-barn", "ARCTIC CHILL"
        css_vars = {"--bg": "#04111f", "--accent": "#5ce1ff", "--accent2": "#d8f8ff", "--panel-border": "#5ce1ff"}
    elif any(w in low for w in ("disco", "party", "rave", "rainbow", "dance", "club")):
        effect, theme, mood = "disco", "synthwave", "DISCO OVERDRIVE"
        css_vars = {"--bg": "#15052d", "--accent": "#ff2bd6", "--accent2": "#25e8ff", "--panel-border": "#ff2bd6"}
    elif any(w in low for w in ("sakura", "flower", "petal", "pink", "anime", "zen", "cozy", "farm")):
        effect, theme, mood = "petals", "neon-barn", "SAKURA ZEN"
        css_vars = {"--bg": "#140914", "--accent": "#ff85c0", "--accent2": "#ffe066", "--panel-border": "#ff85c0"}
    elif any(w in low for w in ("lightning", "storm", "thunder", "zeus", "electric", "yellow", "gold")):
        effect, theme, mood = "lightning", "neon-barn", "THUNDERSTRUCK"
        css_vars = {"--bg": "#080a16", "--accent": "#ffd000", "--accent2": "#66e0ff", "--panel-border": "#ffd000"}
    elif any(w in low for w in ("space", "star", "galaxy", "cosmic", "synth", "vapor", "retro")):
        effect, theme, mood = "stars", "synthwave", "COSMIC SYNTH"
        css_vars = {"--bg": "#0c0424", "--accent": "#ff2bd6", "--accent2": "#25e8ff", "--panel-border": "#9b5cff"}
    else:
        css_vars = {"--accent": "#ffb020", "--accent2": "#00f0ff", "--panel-border": "#ffb020"}

    # Quoted text goes into banner & spotlight; only set headline if explicitly trying to rename title (triggers Bend Law #4 veto!)
    headline = ""
    quoted = re.findall(r'["\']([^"\']{2,60})["\']', p)
    wants_rename = any(w in low for w in ("rename title", "change title", "change header", "rename omacon", "new headline", "replace title"))
    if quoted:
        if wants_rename:
            headline = quoted[0].upper()[:26]
        banner = f"⚡ {author_tag.upper()} DECREES: {quoted[-1]}"
    else:
        if wants_rename:
            headline = "MODIFIED"
        banner = f"⚡ {author_tag.upper()} REMADE THE BOARD: {p[:100]}"

    return {
        "lawCompliant": True,
        "lawVerdict": "Approved by the Built-in Wallboard Oracle under all active Laws.",
        "mood": mood,
        "summary": f"Applied {mood} aesthetic with {effect} overlay for {author_tag}.",
        "theme": theme,
        "cssVars": css_vars,
        "effect": effect,
        "headline": headline,
        "subtitle": f"CURATED BY {author_tag.upper()}",
        "banner": banner,
        "spotlight": quoted[0] if quoted else f"✨ {author_tag} spent points to reshape reality!",
    }


def _extract_json(text: str) -> dict[str, Any]:
    text = text.strip()
    # Strip <think>...</think> blocks from reasoning models like qwen3
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.DOTALL).strip()
    m = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not m:
        raise ValueError("LLM returned no JSON object")
    return json.loads(m.group(0))


ORACLE_CONFIG_KEY = "oracle_config"
MODERATION_STATE_KEY = "moderation_state"
ALLOWED_PROVIDERS = {"ollama", "builtin", "openai", "anthropic"}


def get_moderation_state() -> dict[str, Any]:
    with db_session() as conn:
        raw = kv_get(conn, MODERATION_STATE_KEY) or {}
    return {
        "promptsFrozen": bool(raw.get("promptsFrozen", False)),
        "mutedUserIds": list(dict.fromkeys(str(x) for x in (raw.get("mutedUserIds") or []) if x)),
    }


def set_prompts_frozen(actor: dict[str, Any], frozen: bool) -> dict[str, Any]:
    st = get_moderation_state()
    st["promptsFrozen"] = bool(frozen)
    with db_session() as conn:
        kv_set(conn, MODERATION_STATE_KEY, st)
        msg = f"🔒 Host {actor['tag']} FROZE Wallboard prompts" if frozen else f"🔓 Host {actor['tag']} UNFROZE Wallboard prompts"
        push_event(msg, category="board", conn=conn)
    board_hub.notify_sync("state")
    return st


def set_user_prompt_muted(actor: dict[str, Any], target_user_id: str, muted: bool) -> dict[str, Any]:
    st = get_moderation_state()
    muted_set = set(st["mutedUserIds"])
    if muted:
        muted_set.add(target_user_id)
    else:
        muted_set.discard(target_user_id)
    st["mutedUserIds"] = sorted(muted_set)
    with db_session() as conn:
        kv_set(conn, MODERATION_STATE_KEY, st)
    return st


def _check_prompt_allowed(actor: dict[str, Any]) -> None:
    if actor.get("role") == "admin":
        return
    st = get_moderation_state()
    if st["promptsFrozen"]:
        raise HTTPException(403, "Wallboard prompts are temporarily paused by the Host.")
    if actor["id"] in st["mutedUserIds"]:
        raise HTTPException(403, "Your account is currently muted from submitting Wallboard prompts.")


def get_oracle_config() -> dict[str, Any]:
    """Return effective LLM Oracle config (Admin UI override in SQLite > .env defaults)."""
    with db_session() as conn:
        saved = kv_get(conn, ORACLE_CONFIG_KEY)

    if isinstance(saved, dict) and saved:
        provider = str(saved.get("provider") or "builtin").strip().lower()
        if provider not in ALLOWED_PROVIDERS:
            provider = "builtin"
        raw_host = str(saved.get("ollamaHost") or "").strip()
        model = str(saved.get("model") or "").strip()
        base_url = normalize_ollama_url(raw_host) if raw_host else settings.llm_base_url
        return {
            "provider": provider,
            "ollamaHost": raw_host,
            "baseUrl": base_url,
            "model": model,
            "source": "admin-ui",
        }

    raw_host = settings.ollama_host
    return {
        "provider": settings.llm_provider,
        "ollamaHost": raw_host,
        "baseUrl": settings.llm_base_url,
        "model": settings.llm_model,
        "source": "env",
    }


def set_oracle_config(
    actor: dict[str, Any],
    provider: str,
    ollama_host: str = "",
    model: str = "",
) -> dict[str, Any]:
    """Persist runtime Oracle settings (Admin only). Blank model = auto-pick first available."""
    if actor["role"] != "admin":
        raise HTTPException(403, "Only the Host (Admin) can change Oracle LLM settings")

    prov = str(provider or "").strip().lower()
    raw_host = str(ollama_host or "").strip()
    clean_model = str(model or "").strip()[:120]

    # Convenience: if an Ollama IP/host is supplied without choosing provider, default to ollama
    if not prov:
        prov = "ollama" if raw_host else "builtin"
    if prov not in ALLOWED_PROVIDERS:
        raise HTTPException(400, f"Invalid provider: {prov}")

    base_url = ""
    if prov == "ollama":
        base_url = normalize_ollama_url(raw_host)
        if not base_url:
            raise HTTPException(400, "Enter a valid Ollama IP or URL (e.g. 192.168.10.250)")

    with db_session() as conn:
        kv_set(
            conn,
            ORACLE_CONFIG_KEY,
            {
                "provider": prov,
                "ollamaHost": raw_host,
                "model": clean_model,
            },
        )
        label = f"{prov} ({base_url or 'local'}, {clean_model or 'auto-model'})"
        push_event(f"🔮 {actor['tag']} updated Oracle settings → {label}", category="llm", conn=conn)

    board_hub.notify_sync("state")
    return get_oracle_config()


async def discover_ollama_models(raw_host: str, timeout: float = 4.0) -> dict[str, Any]:
    """Query an Ollama host's /api/tags endpoint and return installed model names."""
    base_url = normalize_ollama_url(raw_host)
    if not base_url:
        return {"reachable": False, "baseUrl": "", "models": [], "firstModel": "", "error": "No Ollama IP/URL configured"}
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.get(f"{base_url}/api/tags")
            r.raise_for_status()
            data = r.json()
            models = [str(m["name"]) for m in (data.get("models") or []) if isinstance(m, dict) and m.get("name")]
            return {
                "reachable": True,
                "baseUrl": base_url,
                "models": models,
                "firstModel": models[0] if models else "",
                "error": "" if models else "Connected to Ollama, but no models are installed yet",
            }
    except Exception as e:
        return {
            "reachable": False,
            "baseUrl": base_url,
            "models": [],
            "firstModel": "",
            "error": str(e)[:160],
        }


async def resolve_ollama_model(client: httpx.AsyncClient, base_url: str, preferred_model: str) -> str:
    """Use preferred_model if specified and available; otherwise pick the first available model."""
    pref = (preferred_model or "").strip()
    models: list[str] = []
    try:
        r = await client.get(f"{base_url}/api/tags", timeout=min(4.0, settings.llm_timeout_secs))
        r.raise_for_status()
        models = [str(m["name"]) for m in (r.json().get("models") or []) if isinstance(m, dict) and m.get("name")]
    except Exception:
        models = []

    if pref:
        if not models:
            return pref
        # Exact match first
        if pref in models:
            return pref
        # Tagless prefix match (e.g. "qwen3" -> "qwen3:latest" or "qwen3:14b")
        pref_l = pref.lower()
        for m in models:
            if m.lower() == pref_l or m.lower().startswith(pref_l + ":"):
                return m
        # Requested model not installed on this Ollama host -> fall back to first available!
        return models[0]

    if models:
        return models[0]
    raise RuntimeError("No models available on Ollama instance")


async def _call_llm(prompt: str, author_tag: str, context_note: str) -> tuple[dict[str, Any], str, str]:
    cfg = get_oracle_config()
    provider = cfg["provider"]
    model = cfg["model"]
    base_url = cfg["baseUrl"]
    sys_msg = SYSTEM_PROMPT.format(laws=laws_prompt_text())
    user_msg = f"Player '{author_tag}' submitted this Wallboard Prompt:\n\"{prompt}\"\n\nBoard context: {context_note}"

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
            return _builtin_interpret(prompt, author_tag), "builtin-fallback", "oracle-v2"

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
            return _builtin_interpret(prompt, author_tag), "builtin-fallback", "oracle-v2"

    if provider == "anthropic" and settings.llm_api_key:
        try:
            async with httpx.AsyncClient(timeout=settings.llm_timeout_secs) as client:
                r = await client.post(
                    "https://api.anthropic.com/v1/messages",
                    headers={
                        "x-api-key": settings.llm_api_key,
                        "anthropic-version": "2023-06-01",
                    },
                    json={
                        "model": model or "claude-3-5-haiku-latest",
                        "max_tokens": 600,
                        "system": sys_msg,
                        "messages": [{"role": "user", "content": user_msg}],
                    },
                )
                r.raise_for_status()
                content = r.json()["content"][0]["text"]
                return _extract_json(content), "anthropic", model or "claude-3-5-haiku-latest"
        except Exception:
            return _builtin_interpret(prompt, author_tag), "builtin-fallback", "oracle-v2"

    return _builtin_interpret(prompt, author_tag), "builtin", "oracle-v2"


async def submit_llm_prompt(actor: dict[str, Any], prompt: str, tier: str = "standard") -> dict[str, Any]:
    """Spend LAN points to prompt the LLM Oracle and live-mutate the TV wallboard."""
    _check_prompt_allowed(actor)
    clean_prompt = " ".join(str(prompt or "").split())[:300]
    if len(clean_prompt) < 4:
        raise HTTPException(400, "Prompt must be at least 4 characters")

    is_major = tier == "overhaul"
    cost = POINT_COSTS["llm_overhaul"] if is_major else POINT_COSTS["llm_vibe"]
    ttl_secs = 1800 if is_major else 900  # 30 min or 15 min

    # Charge points up front; refund if vetoed by Laws / Bend Judge
    bal_before = get_balance(actor["id"])
    try:
        spend_points(actor["id"], cost, "llm_prompt", f"Wallboard Oracle: {clean_prompt[:60]}")
    except InsufficientPointsError as e:
        raise HTTPException(400, str(e))

    with db_session() as conn:
        bs = kv_get(conn, "board_state") or {}
        base_theme = bs.get("theme", "synthwave")
        leaders = [
            f"{r['tag']} ({r['points']} pts)"
            for r in conn.execute("SELECT tag, points FROM users ORDER BY points DESC LIMIT 5").fetchall()
        ]
    context_note = "Top players right now: " + (", ".join(leaders) if leaders else "nobody yet")

    raw_out, provider_used, model_used = await _call_llm(clean_prompt, actor["tag"], context_note)
    raw_css = str(raw_out.get("customCss") or "").strip()
    forbidden_css_found = bool(raw_css and FORBIDDEN_CSS_RE.search(raw_css))
    # Also flag if any raw cssVar attempted url()/javascript: injection
    raw_vars = raw_out.get("cssVars")
    if isinstance(raw_vars, dict):
        for v in raw_vars.values():
            if isinstance(v, str) and FORBIDDEN_CSS_RE.search(v):
                forbidden_css_found = True

    payload = sanitize_payload(raw_out)

    # Deterministic Bend (HVM2) constitutional enforcement gate!
    bend_verdict = bend_judge.evaluate_mutation(
        raw_out,
        payload,
        forbidden_css_found=forbidden_css_found,
        author_points=bal_before,
        cost=cost,
        base_theme=base_theme,
    )

    now = time.time()
    mid = f"mut_{secrets.token_hex(5)}"

    if not bend_verdict["approved"]:
        # Refund points on Bend constitutional veto!
        award_points(actor["id"], cost, "llm_prompt", f"Refund: Bend vetoed (Law #{bend_verdict['law']})")
        verdict_msg = f"[{bend_verdict['engine']} · {bend_verdict['durationMs']}ms] {bend_verdict['reason']}"
        if not payload["lawCompliant"] and payload["lawVerdict"]:
            verdict_msg = f"{verdict_msg} ({payload['lawVerdict']})"
        with db_session() as conn:
            conn.execute(
                """INSERT INTO wallboard_mutations
                   (id, user_id, user_tag, prompt, cost, provider, model, status, law_verdict, summary, payload_json, created_at, expires_at)
                   VALUES (?, ?, ?, ?, 0, ?, ?, 'rejected', ?, ?, '{}', ?, ?)""",
                (mid, actor["id"], actor["tag"], clean_prompt, provider_used, model_used, verdict_msg, payload["summary"], now, now),
            )
            push_event(f"⚖️ Bend VETOED {actor['tag']}'s prompt (Law #{bend_verdict['law']}): refunded!", category="llm", conn=conn)
        board_hub.notify_sync("state")
        return {
            "id": mid,
            "status": "rejected",
            "lawVerdict": verdict_msg,
            "bend": bend_verdict,
            "refunded": True,
            "provider": provider_used,
        }

    # Auto-checkpoint current working state right before applying a new LLM wallboard mutation!
    try:
        from app import checkpoints
        checkpoints.create_checkpoint(
            f"Pre-mutation: {actor['tag']} ({payload['mood']})",
            trigger="auto-pre-mutation",
            author_tag=actor["tag"],
            pinned=False,
        )
    except Exception:
        pass

    verdict_ok = f"[{bend_verdict['engine']} · {bend_verdict['durationMs']}ms] {bend_verdict['reason']}"
    with db_session() as conn:
        conn.execute("UPDATE wallboard_mutations SET status = 'expired' WHERE status = 'active'")
        conn.execute(
            """INSERT INTO wallboard_mutations
               (id, user_id, user_tag, prompt, cost, provider, model, status, law_verdict, summary, payload_json, created_at, expires_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?, ?)""",
            (
                mid, actor["id"], actor["tag"], clean_prompt, cost, provider_used, model_used,
                verdict_ok, payload["summary"], json.dumps(payload, ensure_ascii=False),
                now, now + ttl_secs,
            ),
        )
        push_event(f"🔮 {actor['tag']} reshaped the TV: [{payload['mood']}] ({cost} pts)", category="llm", conn=conn)

    board_hub.notify_sync("mutation", {"id": mid})
    return {
        "id": mid,
        "status": "active",
        "cost": cost,
        "provider": provider_used,
        "model": model_used,
        "expiresAt": now + ttl_secs,
        "bend": bend_verdict,
        "payload": payload,
    }


def trigger_shop_item(actor: dict[str, Any], item: str, text: str = "", preset: str = "") -> dict[str, Any]:
    """Quick Point Shop effects (no LLM prompt required)."""
    _check_prompt_allowed(actor)
    now = time.time()
    if item == "confetti":
        cost = POINT_COSTS["shop_confetti"]
        msg = " ".join(text.split())[:90] or f"🎉 {actor['tag']} popped confetti on the TV!"
        payload = sanitize_payload({
            "mood": "CONFETTI BLAST",
            "effect": "confetti",
            "spotlight": msg,
            "banner": msg,
            "summary": msg,
        })
        ttl = 90
    elif item == "spotlight":
        cost = POINT_COSTS["shop_spotlight"]
        msg = " ".join(text.split())[:100]
        if len(msg) < 2:
            raise HTTPException(400, "Enter a spotlight message to broadcast on the TV")
        payload = sanitize_payload({
            "mood": "SPOTLIGHT",
            "effect": "stars",
            "spotlight": f"📢 {actor['tag']}: {msg}",
            "banner": f"📢 {actor['tag'].upper()} SAYS: {msg}",
            "summary": f"Spotlight announcement by {actor['tag']}",
        })
        ttl = 300
    elif item == "preset":
        if preset not in PRESET_VIBES:
            raise HTTPException(400, "Unknown preset vibe")
        cost = POINT_COSTS["shop_theme"]
        p = PRESET_VIBES[preset]
        payload = sanitize_payload({**p, "subtitle": f"ACTIVATED BY {actor['tag'].upper()}"})
        ttl = 900
    else:
        raise HTTPException(400, "Unknown shop item")

    try:
        spend_points(actor["id"], cost, "shop", f"Point Shop: {item}")
    except InsufficientPointsError as e:
        raise HTTPException(400, str(e))

    mid = f"shop_{secrets.token_hex(4)}"
    with db_session() as conn:
        conn.execute("UPDATE wallboard_mutations SET status = 'expired' WHERE status = 'active'")
        conn.execute(
            """INSERT INTO wallboard_mutations
               (id, user_id, user_tag, prompt, cost, provider, model, status, law_verdict, summary, payload_json, created_at, expires_at)
               VALUES (?, ?, ?, ?, ?, 'shop', 'preset', 'active', 'Point Shop item', ?, ?, ?, ?)""",
            (mid, actor["id"], actor["tag"], f"[Shop:{item}] {text or preset}", cost, payload["summary"], json.dumps(payload), now, now + ttl),
        )
        push_event(f"🛍 {actor['tag']} triggered {payload['mood']}! (-{cost} pts)", category="shop", conn=conn)

    board_hub.notify_sync("mutation", {"id": mid})
    return {"id": mid, "status": "active", "cost": cost, "expiresAt": now + ttl, "payload": payload}


def revert_active_mutation(actor: dict[str, Any]) -> dict[str, Any]:
    """Revert/dispel active TV mutation.

    Free for the Host or the original prompt author; any other player can pay
    POINT_COSTS['game_purge'] (60 PTS) to roll back the active TV vibe!
    """
    from app import auth as _auth

    with db_session() as conn:
        row = conn.execute("SELECT * FROM wallboard_mutations WHERE status = 'active' ORDER BY created_at DESC LIMIT 1").fetchone()
        if row is None:
            return {"ok": True, "reverted": False, "cost": 0}
        is_free = _auth.is_host_admin(actor) or row["user_id"] == actor["id"]
        if not is_free:
            _check_prompt_allowed(actor)
            cost = POINT_COSTS["game_purge"]
            try:
                spend_points(actor["id"], cost, "llm_prompt", f"Dispelled TV vibe by {row['user_tag']}", conn=conn)
            except InsufficientPointsError as e:
                raise HTTPException(400, str(e))
        else:
            cost = 0
        conn.execute("UPDATE wallboard_mutations SET status = 'reverted' WHERE id = ?", (row["id"],))
        note = f" (-{cost} pts)" if cost > 0 else ""
        push_event(f"↩ {actor['tag']} rolled back the active TV vibe{note}", category="llm", conn=conn)
    board_hub.notify_sync("mutation", {"id": None})
    return {"ok": True, "reverted": True, "cost": cost, "balance": get_balance(actor["id"])}


def get_active_mutation() -> dict[str, Any] | None:
    now = time.time()
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM wallboard_mutations WHERE status = 'active' ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        if row["expires_at"] <= now:
            conn.execute("UPDATE wallboard_mutations SET status = 'expired' WHERE id = ?", (row["id"],))
            return None
        return {
            "id": row["id"],
            "userId": row["user_id"],
            "userTag": row["user_tag"],
            "prompt": row["prompt"],
            "cost": row["cost"],
            "provider": row["provider"],
            "model": row["model"],
            "lawVerdict": row["law_verdict"],
            "summary": row["summary"],
            "payload": json.loads(row["payload_json"] or "{}"),
            "createdAt": row["created_at"],
            "expiresAt": row["expires_at"],
        }


def list_mutation_history(limit: int = 20) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM wallboard_mutations ORDER BY created_at DESC LIMIT ?",
            (min(limit, 50),),
        ).fetchall()
        return [
            {
                "id": r["id"],
                "userTag": r["user_tag"],
                "prompt": r["prompt"],
                "cost": r["cost"],
                "provider": r["provider"],
                "model": r["model"],
                "status": r["status"],
                "lawVerdict": r["law_verdict"],
                "summary": r["summary"],
                "payload": json.loads(r["payload_json"] or "{}"),
                "createdAt": r["created_at"],
                "expiresAt": r["expires_at"],
            }
            for r in rows
        ]
