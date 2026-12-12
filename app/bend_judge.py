"""Python bridge for the IMMUTABLE Bend (HVM2) Wallboard Constitutional Judge.

Every LLM wallboard mutation is evaluated deterministically by executing
`laws/wallboard_laws.bend` on HVM2 via the `bend` binary.

Constitutional guarantees:
  1. Immutable: Defined Bend laws cannot be toggled, weakened, or repealed at runtime.
  2. Tamper-evident: The SHA-256 hash of `laws/wallboard_laws.bend` is sealed at startup
     and verified before every ruling.
  3. Fail-closed: If the Bend/HVM2 runtime is missing or fails, mutations are vetoed
     rather than bypassing Bend.
"""
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from app.config import ROOT_DIR

BEND_LAW_FILE = ROOT_DIR / "laws" / "wallboard_laws.bend"
BEND_GAME_LAW_FILE = ROOT_DIR / "laws" / "game_laws.bend"

VETO_MESSAGES: dict[int, str] = {
    101: "Law #1 (Readability): Forbidden CSS directive detected (display:none, url(), javascript:, etc.).",
    102: "Law #1 (Readability): Text/Background luminance contrast is too low to read on the TV.",
    103: "Law #1 (Readability): Accent/Background luminance contrast is too low for visible UI borders.",
    104: "Law #1 (Readability): Headline, banner, or spotlight text exceeds safe TV bounds.",
    201: "Law #2 (Earn Your Power): Insufficient Wallboard Points for this mutation.",
    301: "Law #3 (No Raw CSS): Raw customCss overrides are permanently forbidden by immutable Bend Law.",
    401: "Law #4 (Preserve OMACON LAN): The \"OMACON LAN\" title and header bar are permanently locked and cannot be modified.",
    500: "Constitutional Lock: Bend (HVM2) runtime is required and unavailable — mutation blocked.",
    501: "Constitutional Lock: laws/wallboard_laws.bend failed SHA-256 immutability verification.",
}

GAME_VETO_MESSAGES: dict[int, str] = {
    101: "Game Law #1 (Playable Physics): Combined stacked multiplier falls outside the safe band [0.50x .. 2.00x]. Purge an older layer or tone down the boost!",
    102: "Game Law #1 (Stack Limit): This game already has 6 stacked rules. Pay to purge a layer before adding another!",
    103: "Game Law #1 (Safe Text): Rule title (> 42 chars) or banner (> 140 chars) exceeds safe bounds.",
    201: "Game Law #2 (Earn Your Power): Insufficient Wallboard Points balance for this game prompt.",
    202: "Game Law #2 (Zero Point-Printing): Wallboard PTS rewards are permanently locked at 1.0x and in-game currency/XP multipliers are capped at 2.0x.",
    301: "Game Law #3 (Symmetric Fairness): Per-player buffs or nerfs are permanently forbidden — every Night Rule must affect the whole LAN equally.",
    401: "Game Law #4 (Season 1 Blob Purity): Guns, weapons, and perks are permanently forbidden in Blob Arena.",
    500: "Constitutional Lock: Bend (HVM2) runtime is required and unavailable — game mutation blocked.",
    501: "Constitutional Lock: laws/game_laws.bend failed SHA-256 immutability verification.",
}

IMMUTABLE_GAME_LAWS: dict[str, dict[str, Any]] = {
    "playable_physics_bounds": {
        "label": "Game Law #1 · Playable Physics & Stack Cap",
        "desc": "Combined stacked multipliers stay within [0.50x .. 2.00x] and max 6 stacked layers per game.",
        "immutable": True,
    },
    "zero_point_printing": {
        "label": "Game Law #2 · Zero Point-Printing",
        "desc": "Wallboard PTS multipliers are permanently locked at 1.0x; in-game Gold/Blood/Coins/XP capped at 2.0x.",
        "immutable": True,
    },
    "symmetric_fairness": {
        "label": "Game Law #3 · Symmetric Global Rules Only",
        "desc": "Permanently vetoes prompts that buff or nerf a specific player by name.",
        "immutable": True,
    },
    "season1_blob_purity": {
        "label": "Game Law #4 · Season 1 Blob Purity",
        "desc": "Blob Arena remains pure classic agar.io — permanently vetoes guns, weapons, and perks.",
        "immutable": True,
    },
}

IMMUTABLE_LAWS: dict[str, dict[str, Any]] = {
    "forbid_dangerous_css": {
        "label": "Law #1 · Block Board-Hiding & XSS CSS",
        "desc": "Permanently vetoes display:none, url(), javascript:, position:fixed, and script tags.",
        "immutable": True,
    },
    "enforce_luminance_contrast": {
        "label": "Law #1 · Enforce Luminance Contrast",
        "desc": "Bend computes RGB relative luminance on --bg, --text, and --accent and vetoes unreadable palettes.",
        "immutable": True,
    },
    "enforce_text_bounds": {
        "label": "Law #1 · Safe TV Text Bounds",
        "desc": "Permanently caps headline (28), marquee banner (140), and spotlight (100) lengths.",
        "immutable": True,
    },
    "earn_your_power": {
        "label": "Law #2 · Earn Your Power",
        "desc": "Permanently verifies player Wallboard Points balance >= mutation cost in Bend.",
        "immutable": True,
    },
    "strict_no_raw_css": {
        "label": "Law #3 · Strict No-Raw-CSS",
        "desc": "Only whitelisted CSS variables and built-in canvas FX may touch the TV (blocks customCss).",
        "immutable": True,
    },
    "lock_omacon_header": {
        "label": "Law #4 · Lock \"OMACON LAN\" Title & Header",
        "desc": "Permanently prevents any prompt from renaming \"OMACON LAN\" or altering the top header bar.",
        "immutable": True,
    },
}

HEADER_TAMPER_RE = re.compile(
    r"(#board-logo|\.lan-nav|\.lan-brand|\.hdr\b|\bheader\b|--nav-bg|--nav-border)",
    re.IGNORECASE,
)

THEME_DEFAULTS = {
    "synthwave": {"--bg": "#14052b", "--text": "#fbeaff", "--accent": "#25e8ff"},
    "neon-barn": {"--bg": "#05070b", "--text": "#e6edf5", "--accent": "#00d8ff"},
    "terminal": {"--bg": "#020602", "--text": "#7dff6a", "--accent": "#7dff6a"},
}

_VETO_RE = re.compile(r"Verdict/Veto(?:/tag)?\s+(\d+)\s+(\d+)")
_HEX_RE = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_RGB_RE = re.compile(r"^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)")


def _compute_law_hash() -> str:
    if not BEND_LAW_FILE.is_file():
        return ""
    return hashlib.sha256(BEND_LAW_FILE.read_bytes()).hexdigest()


def _compute_game_law_hash() -> str:
    if not BEND_GAME_LAW_FILE.is_file():
        return ""
    return hashlib.sha256(BEND_GAME_LAW_FILE.read_bytes()).hexdigest()


# Seal the immutable Bend constitution hashes at process startup
SEALED_LAW_SHA256 = _compute_law_hash()
SEALED_GAME_LAW_SHA256 = _compute_game_law_hash()


def _find_bin(name: str, env_var: str) -> str | None:
    override = os.environ.get(env_var, "").strip()
    if override and os.path.isfile(override):
        return override
    found = shutil.which(name)
    if found:
        return found
    for candidate in (Path.home() / ".cargo" / "bin" / name, Path("/usr/local/bin") / name):
        if candidate.is_file():
            return str(candidate)
    return None


def parse_color_rgb(val: str | None, fallback: tuple[float, float, float]) -> tuple[float, float, float]:
    if not val or not isinstance(val, str):
        return fallback
    s = val.strip()
    m = _HEX_RE.match(s)
    if m:
        hx = m.group(1)
        if len(hx) == 3:
            r, g, b = (int(c * 2, 16) / 255.0 for c in hx)
        else:
            r, g, b = int(hx[0:2], 16) / 255.0, int(hx[2:4], 16) / 255.0, int(hx[4:6], 16) / 255.0
        return (round(r, 4), round(g, 4), round(b, 4))
    m2 = _RGB_RE.match(s)
    if m2:
        r, g, b = (min(255, int(m2.group(i))) / 255.0 for i in (1, 2, 3))
        return (round(r, 4), round(g, 4), round(b, 4))
    return fallback


def get_clauses() -> dict[str, bool]:
    """All immutable Bend laws are permanently enforced (True)."""
    return {k: True for k in IMMUTABLE_LAWS}


def _bend_source_lib() -> str:
    src = BEND_LAW_FILE.read_text(encoding="utf-8")
    return src.split("# Default self-check entrypoint")[0]


def _bend_game_source_lib() -> str:
    src = BEND_GAME_LAW_FILE.read_text(encoding="utf-8")
    return src.split("# Default self-check entrypoint")[0]


def evaluate_mutation(
    raw_payload: dict[str, Any],
    sanitized_payload: dict[str, Any],
    *,
    forbidden_css_found: bool = False,
    author_points: int = 100,
    cost: int = 75,
    base_theme: str = "synthwave",
) -> dict[str, Any]:
    """Run the immutable Bend (HVM2) constitutional judge on a candidate wallboard mutation.

    Fail-closed: requires the real `bend` + `hvm` runtime and verifies the SHA-256 hash
    of `laws/wallboard_laws.bend` before issuing a ruling.
    """
    t0 = time.perf_counter()

    # 1. Verify laws/wallboard_laws.bend has not been mutated since startup
    current_hash = _compute_law_hash()
    if not current_hash or current_hash != SEALED_LAW_SHA256:
        dt_ms = round((time.perf_counter() - t0) * 1000, 1)
        return {
            "approved": False,
            "law": 0,
            "code": 501,
            "reason": VETO_MESSAGES[501],
            "engine": "bend-hvm2-locked",
            "durationMs": dt_ms,
            "rawOutput": "IntegrityError",
        }

    # 2. Require live Bend + HVM2 binaries (fail-closed)
    bend_bin = _find_bin("bend", "BEND_BIN")
    hvm_bin = _find_bin("hvm", "HVM_BIN")
    if not (bend_bin and hvm_bin):
        dt_ms = round((time.perf_counter() - t0) * 1000, 1)
        return {
            "approved": False,
            "law": 0,
            "code": 500,
            "reason": VETO_MESSAGES[500],
            "engine": "bend-hvm2-missing",
            "durationMs": dt_ms,
            "rawOutput": "BendBinaryMissing",
        }

    theme_key = sanitized_payload.get("theme") or base_theme
    defaults = THEME_DEFAULTS.get(theme_key, THEME_DEFAULTS["synthwave"])
    css_vars = sanitized_payload.get("cssVars") or {}

    bg_rgb = parse_color_rgb(css_vars.get("--bg"), parse_color_rgb(defaults["--bg"], (0.08, 0.02, 0.17)))
    tx_rgb = parse_color_rgb(css_vars.get("--text"), parse_color_rgb(defaults["--text"], (0.98, 0.92, 1.0)))
    ac_rgb = parse_color_rgb(css_vars.get("--accent"), parse_color_rgb(defaults["--accent"], (0.15, 0.91, 1.0)))

    headline = str(raw_payload.get("headline") or "").strip()
    banner = str(raw_payload.get("banner") or "")
    spotlight = str(raw_payload.get("spotlight") or "")
    raw_custom_css = str(raw_payload.get("customCss") or "").strip()
    raw_vars = raw_payload.get("cssVars") if isinstance(raw_payload.get("cssVars"), dict) else {}

    modifies_title = bool(headline and headline.upper() != "OMACON LAN")
    modifies_header_css = bool(
        HEADER_TAMPER_RE.search(raw_custom_css)
        or any(HEADER_TAMPER_RE.search(str(k)) for k in raw_vars.keys())
    )
    modifies_identity = 1 if (modifies_title or modifies_header_css) else 0

    call_args = (
        1 if forbidden_css_found else 0,
        bg_rgb[0], bg_rgb[1], bg_rgb[2],
        tx_rgb[0], tx_rgb[1], tx_rgb[2],
        ac_rgb[0], ac_rgb[1], ac_rgb[2],
        len(headline), len(banner), len(spotlight),
        max(0, int(author_points)),
        max(0, int(cost)),
        1 if len(raw_custom_css) > 0 else 0,
        modifies_identity,
    )

    args_str = ", ".join(f"{x:.4f}" if isinstance(x, float) else str(int(x)) for x in call_args)
    program = _bend_source_lib() + f"\ndef main():\n  return judge({args_str})\n"
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".bend", encoding="utf-8", delete=False) as tf:
            tf.write(program)
            tmp_path = tf.name
        res = subprocess.run(
            [bend_bin, "--hvm-bin", hvm_bin, "run-rs", tmp_path],
            capture_output=True,
            text=True,
            timeout=10,
        )
        dt_ms = round((time.perf_counter() - t0) * 1000, 1)
        out = (res.stdout or "").strip()
        if res.returncode == 0:
            if "Verdict/Approve" in out:
                return {
                    "approved": True,
                    "law": 0,
                    "code": 0,
                    "reason": f"Immutable Bend HVM2 check passed ({dt_ms}ms).",
                    "engine": "bend-hvm2",
                    "durationMs": dt_ms,
                    "rawOutput": out,
                }
            m = _VETO_RE.search(out)
            if m:
                law_num, code = int(m.group(1)), int(m.group(2))
                return {
                    "approved": False,
                    "law": law_num,
                    "code": code,
                    "reason": VETO_MESSAGES.get(code, f"Vetoed by Immutable Bend Law #{law_num} (code {code})."),
                    "engine": "bend-hvm2",
                    "durationMs": dt_ms,
                    "rawOutput": out,
                }
    except Exception:
        pass
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    dt_ms = round((time.perf_counter() - t0) * 1000, 1)
    return {
        "approved": False,
        "law": 0,
        "code": 500,
        "reason": VETO_MESSAGES[500],
        "engine": "bend-hvm2-error",
        "durationMs": dt_ms,
        "rawOutput": "BendExecutionFailed",
    }


def evaluate_game_mutator(
    *,
    min_mult: float,
    max_mult: float,
    stack_depth: int,
    title_len: int,
    banner_len: int,
    author_points: int,
    cost: int,
    pts_mult: float = 1.0,
    econ_mult: float = 1.0,
    targeted_player: bool = False,
    blob_purity_violation: bool = False,
) -> dict[str, Any]:
    """Run the immutable Bend (HVM2) Game Constitution on a candidate stacked game mutator.

    Evaluates the COMPOSED effective state (existing layers + new layer).
    Fail-closed: requires real `bend` + `hvm` and verifies SHA-256 of `laws/game_laws.bend`.
    """
    t0 = time.perf_counter()

    current_hash = _compute_game_law_hash()
    if not current_hash or current_hash != SEALED_GAME_LAW_SHA256:
        dt_ms = round((time.perf_counter() - t0) * 1000, 1)
        return {
            "approved": False,
            "law": 0,
            "code": 501,
            "reason": GAME_VETO_MESSAGES[501],
            "engine": "bend-hvm2-locked",
            "durationMs": dt_ms,
            "rawOutput": "IntegrityError",
        }

    bend_bin = _find_bin("bend", "BEND_BIN")
    hvm_bin = _find_bin("hvm", "HVM_BIN")
    if not (bend_bin and hvm_bin):
        dt_ms = round((time.perf_counter() - t0) * 1000, 1)
        return {
            "approved": False,
            "law": 0,
            "code": 500,
            "reason": GAME_VETO_MESSAGES[500],
            "engine": "bend-hvm2-missing",
            "durationMs": dt_ms,
            "rawOutput": "BendBinaryMissing",
        }

    call_args = (
        round(float(min_mult), 4),
        round(float(max_mult), 4),
        max(0, int(stack_depth)),
        max(0, int(title_len)),
        max(0, int(banner_len)),
        max(0, int(author_points)),
        max(0, int(cost)),
        round(float(pts_mult), 4),
        round(float(econ_mult), 4),
        1 if targeted_player else 0,
        1 if blob_purity_violation else 0,
    )
    args_str = ", ".join(f"{x:.4f}" if isinstance(x, float) else str(int(x)) for x in call_args)
    program = _bend_game_source_lib() + f"\ndef main():\n  return judge_game({args_str})\n"
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".bend", encoding="utf-8", delete=False) as tf:
            tf.write(program)
            tmp_path = tf.name
        res = subprocess.run(
            [bend_bin, "--hvm-bin", hvm_bin, "run-rs", tmp_path],
            capture_output=True,
            text=True,
            timeout=10,
        )
        dt_ms = round((time.perf_counter() - t0) * 1000, 1)
        out = (res.stdout or "").strip()
        if res.returncode == 0:
            if "Verdict/Approve" in out:
                return {
                    "approved": True,
                    "law": 0,
                    "code": 0,
                    "reason": f"Immutable Bend Game Laws passed ({dt_ms}ms).",
                    "engine": "bend-hvm2",
                    "durationMs": dt_ms,
                    "rawOutput": out,
                }
            m = _VETO_RE.search(out)
            if m:
                law_num, code = int(m.group(1)), int(m.group(2))
                return {
                    "approved": False,
                    "law": law_num,
                    "code": code,
                    "reason": GAME_VETO_MESSAGES.get(code, f"Vetoed by Immutable Bend Game Law #{law_num} (code {code})."),
                    "engine": "bend-hvm2",
                    "durationMs": dt_ms,
                    "rawOutput": out,
                }
    except Exception:
        pass
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    dt_ms = round((time.perf_counter() - t0) * 1000, 1)
    return {
        "approved": False,
        "law": 0,
        "code": 500,
        "reason": GAME_VETO_MESSAGES[500],
        "engine": "bend-hvm2-error",
        "durationMs": dt_ms,
        "rawOutput": "BendExecutionFailed",
    }


def get_game_bend_info() -> dict[str, Any]:
    source = BEND_GAME_LAW_FILE.read_text(encoding="utf-8") if BEND_GAME_LAW_FILE.is_file() else ""
    return {
        "immutable": True,
        "sha256": SEALED_GAME_LAW_SHA256,
        "file": "laws/game_laws.bend",
        "source": source,
        "clauses": {k: True for k in IMMUTABLE_GAME_LAWS},
        "clauseMeta": IMMUTABLE_GAME_LAWS,
    }


def get_bend_info() -> dict[str, Any]:
    bend_bin = _find_bin("bend", "BEND_BIN")
    hvm_bin = _find_bin("hvm", "HVM_BIN")
    version = "not installed"
    if bend_bin:
        try:
            r = subprocess.run([bend_bin, "--version"], capture_output=True, text=True, timeout=3)
            if r.returncode == 0:
                version = r.stdout.strip()
        except Exception:
            pass
    source = BEND_LAW_FILE.read_text(encoding="utf-8") if BEND_LAW_FILE.is_file() else ""
    return {
        "available": bool(bend_bin and hvm_bin),
        "required": True,
        "immutable": True,
        "sha256": SEALED_LAW_SHA256,
        "version": version,
        "file": "laws/wallboard_laws.bend",
        "source": source,
        "clauses": get_clauses(),
        "clauseMeta": IMMUTABLE_LAWS,
        "gameLaws": get_game_bend_info(),
    }
