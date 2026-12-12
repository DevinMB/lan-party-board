# AGENTS.md — OMACON LAN Gaming Hub & Wallboard v2

Self-hosted LAN party gaming hub, unified points economy, LLM Wallboard Oracle (guarded by immutable Bend HVM2 laws), and 1920×1080 live TV wallboard.

## Where Everything Lives

- `app/main.py` — FastAPI entrypoint, REST APIs, WebSockets (`/ws/board`, `/ws`, `/ws/td`), static `/assets` mount, HTML page routes.
- `app/` — Core platform: `auth.py` (scrypt + HttpOnly cookie sessions), `board.py` (wallboard state/layout), `economy.py` (SQLite `point_ledger`), `llm_wallboard.py` (Oracle providers + sanitization), `bend_judge.py` (HVM2 constitutional judge runner), `game_mutators.py` (stackable Night Rules), `laws.py`, `checkpoints.py`, `db.py` (SQLite WAL), `config.py`.
- `app/games/` — 5 game engines: `blob_arena.py` (20Hz WS), `tower_defense.py` (10Hz WS), `farming.py`, `vampire_wars.py`, `pet_battle.py`.
- `laws/` — Immutable Bend HVM2 policy evaluators (`wallboard_laws.bend`, `game_laws.bend`).
- `frontend/` — Standalone HTML pages (`tv.html`, `hub.html`, `game.html`, `td.html`, `farm.html`, `vampire.html`, `pets.html`, `studio.html`, `admin.html`).
- `frontend/assets/` — `shared.css` (3 scenes: `synth`, `vector`, `terminal`), `shared.js`, `icons.js` (SVG icons/medals/crops), `fonts/`, and WebP art in `art/`.
- `tests/test_suite.py` — End-to-end pytest suite (13 tests covering auth, economy, Bend HVM2, games, checkpoints, WS).
- `Dockerfile` / `docker-compose.yml` / `deploy/` — Container & host deployment (`server-setup.sh`, `pi-kiosk-setup.sh`).

## Non-Negotiable Invariants

1. **Single worker only (`--workers 1`):** `blob_arena`, `tower_defense`, and `ws_bridge` hold live in-memory loops in the Uvicorn process.
2. **Immutable Bend HVM2 laws:** Never bypass `bend_judge.py`, weaken `laws/*.bend`, allow raw `customCss`, or rename the `OMACON LAN` TV header (Law #4).
3. **CSS theme compatibility:** Shared theme variables live in `frontend/assets/shared.css` (`--panel`, `--text`, `--accent`, `--accent2`, `--border`, plus `--card-bg`/`--fg` aliases). Bump `?v=` query strings when changing `shared.css`, `shared.js`, or `icons.js`.
4. **No secrets or DBs in git:** `.env` and `data/` (`lanboard.db*`, `checkpoints/`) are gitignored and live only on the host.
5. **Art assets:** Keep raster art optimized as WebP under `frontend/assets/art/` (no baked-in text so HTML overlays stay crisp across themes).

## Common Commands

- **Run locally:** `uv run uvicorn app.main:app --host 0.0.0.0 --port 8080`
- **Run tests:** `uv run pytest -v`
- **Production host:** `http://192.168.10.36:8080/` (`devin@192.168.10.36`, hostname `lan-wallboard`, managed via Argus companion + `DevinMB/homelab-stacks`).
- **GitHub repo:** `DevinMB/lan-party-board` (private; container image target `ghcr.io/devinmb/lan-party-board`).

## Done Criteria Before Pushing

1. `uv run pytest -v` passes with zero failures.
2. Every referenced `/assets/*` path returns HTTP 200 and no undefined CSS variables exist across `frontend/*.html`.
3. Visual/layout changes are checked in headless Chromium (1920×1080 for `/tv`, desktop/mobile for Hub & games).
