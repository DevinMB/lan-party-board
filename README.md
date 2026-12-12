# OMACON LAN Gaming Hub & Wallboard v2

A full-fledged self-hosted LAN party gaming hub and 1920×1080 live TV wallboard — revived from the original Raspberry Pi `omacon-lan` project and upgraded for dedicated Proxmox server hosting with a thin Raspberry Pi TV kiosk client.

## What's Inside

### Core Platform
- **Unique User Sessions:** Fast LAN-friendly registration & login (Gamer Tag + PIN, scrypt-hashed, `HttpOnly` cookie sessions persisted in SQLite WAL). Your session automatically carries across every game, vote, sticky note, and leaderboard entry.
- **Unified LAN Points Economy (`🪙 PTS`):** Every player starts with 100 PTS and earns more across all 5 games, main-event LAN match wins, and achievements. Every transaction is recorded in an auditable SQLite `point_ledger`.
- **🔮 Wallboard LLM Oracle & Point Shop (`/studio`):** Spend Points (50 pts standard / 100 pts major overhaul) to submit natural-language prompts that restyle the live TV wallboard (colors, particle/canvas effects, marquee ticker, headline, spotlight). Supports **local Ollama** (e.g., your Proxmox `qwen3:14b`), **OpenAI-compatible**, **Anthropic**, plus a **Built-in Offline Oracle** fallback. All output is strictly sanitized against XSS and checked against active Laws.
- **⚖️ Laws of the Wallboard + Bend Constitutional Judge (`/studio#laws`, `laws/wallboard_laws.bend`):** Every LLM Wallboard prompt passes through a pure-functional **Bend (HVM2)** policy evaluator before touching the TV — enforcing RGB luminance contrast math, forbidden CSS blocks, text bounds, and toggleable constitutional clauses (*Ban Strobe FX*, *Headline Lock*, *No Raw CSS*, *Calm TV Mode*) in ~33ms with zero I/O or side effects. Any player can spend **500 PTS** to propose a Law for a LAN majority vote.
- **Live 1920×1080 TV Wallboard (`/?mode=tv` / `/tv`) & Drag-and-Drop Editor (`/board`):** Real-time WebSocket push (`/ws/board`), 3 base skins (Vector, Synthwave, Terminal), live LLM particle FX canvas (`confetti`, `snow`, `fire`, `matrix`, `stars`, `blood-rain`, `disco`, `vhs`, `petals`, `lightning`), TV overscan safe margin, OLED burn-in pixel shift, QR code join, voting, timers, sticky notes, and Undo.

### 5 Integrated Games
1. **🌾 Night Farm (`/farm`)** — Persistent overnight real-time farming simulator. Plant 45-second quick crops or 6-hour overnight crops (Moonberry, Starlight Truffle), ride rotating LAN weather (Rainstorms auto-water everyone; Blood Moons spawn Golden Mutants!), fill Night Market Orders for big Wallboard Points, upgrade your farm up to 36 plots, and water friends' farms.
2. **🧛 Vampire Wars (`/vampire`)** — Classic Zynga Mafia Wars / Vampire Wars RPG. Spend Energy on Night Missions, buy passive Blood-generating Minions (with x1 / x5 / x10 bulk discounts), master Offensive/Defensive/Movement Abilities, recruit LAN friends into your Coven, bank Blood in your Vault, spend Rage to ambush rival players, and post/claim Hitlist Bounties.
3. **🫧 Blob Arena — Season 1 Classic (`/game`)** — Pure classic agar.io-style Blob Arena (no guns, no perks, no gimmicks). Steer with mouse or touch, split, eject, eat dots & smaller blobs, 5-minute rounds with bot fill.
4. **🗼 Tower Defense — Season 3: FIRE (`/td`)** — Co-op 10Hz multi-lane tower defense across Inferno, Caldera, and Ashlands with 8 towers, 16 roguelike relics, 9 enemy types, Phoenixes, Bosses, and stacking mutations.
5. **🥚 Tamagotchi Pet Battle (`/pets`)** — Adopt from 6 elemental starter eggs, watch your animated canvas companion bounce/sleep/wear hats, keep care meters high (or unlock a chaotic Feral Gremlin aura!), evolve across 4 stages, and battle other LAN players' pets or PvE bosses in animated turn-based elemental duels.

---

## Recommended Proxmox Host Specs

Because the real-time game loops (`Blob Royale` at 20Hz + `Tower Defense` at 10Hz) run inside a single Python worker with SQLite WAL persistence, this app is very lightweight:

| Tier | Proxmox Type | vCPU | RAM | Disk | Notes |
|---|---|---|---|---|---|
| **Recommended** | Debian 12 / Ubuntu 24.04 **LXC** (or VM) | **4 cores** | **2–4 GB** | **16 GB SSD** | Easily handles 20–30 concurrent LAN players across all 5 games + WebSockets + SQLite backups (~180–300 MB typical RAM). |
| **Minimal** | Debian 12 LXC | 2 cores | 1 GB | 8 GB SSD | Plenty for a 6–12 person LAN party. |
| **LLM Oracle** | Separate existing Ollama host (recommended) | — | — | — | Point `LLM_PROVIDER=ollama` & `LLM_BASE_URL=http://<ollama-ip>:11434` at your existing Proxmox Ollama server (e.g. Radeon 780M running `qwen3:14b`). |

> **Important:** Run Uvicorn with `--workers 1` (already configured in `Dockerfile` and `deploy/server-setup.sh`) because Blob Royale, Tower Defense, and the WebSocket broadcast hub maintain live in-memory game loops in the server process.

---

## Quick Start

### 1. Local Development
```bash
uv sync
cp .env.example .env
uv run uvicorn app.main:app --host 0.0.0.0 --port 8080
```
Open:
- Player Hub: `http://localhost:8080/`
- TV Wallboard: `http://localhost:8080/?mode=tv`
- Wallboard Editor: `http://localhost:8080/board`

### 2. Proxmox Deployment (Docker Compose — Recommended)
```bash
cp .env.example .env
# Edit .env:
#   PUBLIC_URL=http://192.168.10.50:8080   (your Proxmox LXC/VM LAN IP!)
#   ADMIN_PIN=your-secret-pin
#   LLM_PROVIDER=ollama
#   LLM_BASE_URL=http://192.168.10.250:11434
#   LLM_MODEL=qwen3:14b
docker compose up -d --build
```
All persistent data lives in `./data/lanboard.db`.

### 3. Proxmox Bare-Metal Systemd (Alternative to Docker)
```bash
sudo bash deploy/server-setup.sh
```

### 4. Raspberry Pi Thin TV Kiosk Client
On the Raspberry Pi plugged into the TV (no game server runs on the Pi anymore!):
```bash
sudo bash deploy/pi-kiosk-setup.sh http://192.168.10.50:8080
```

### 5. Importing Old `omacon-lan/state.json` (Optional)
To seed the new database with your historical players, scores, sticky notes, and games on first boot, set:
```bash
LEGACY_STATE_PATH=/path/to/old/state.json
```
Legacy players can claim their old tag by signing in and setting a 4-digit PIN on their first visit.

---

## Running Tests
```bash
uv run pytest -v
```
