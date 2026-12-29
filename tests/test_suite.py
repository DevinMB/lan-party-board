"""Comprehensive end-to-end tests for OMACON LAN Gaming Hub & Wallboard v2."""
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import bend_judge, db, llm_wallboard
from app.main import app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "builtin")
    monkeypatch.setenv("OLLAMA_HOST", "")
    monkeypatch.setenv("ADMIN_ONLY_TAG", "")
    db.set_db_path(tmp_path / "test_lanboard.db")
    with TestClient(app) as c:
        yield c
    db.set_db_path(None)


def _new_client(tmp_path: Path) -> TestClient:
    return TestClient(app)


def test_pages_and_health(client: TestClient):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["ok"] is True

    for path in ["/", "/?mode=tv", "/tv", "/board", "/game", "/td", "/farm", "/vampire", "/pets", "/siege", "/studio"]:
        resp = client.get(path)
        assert resp.status_code == 200, f"Failed {path}"
        assert "<!doctype html>" in resp.text.lower()


def test_auth_sessions_roles_and_legacy_import(tmp_path: Path):
    # Create a legacy state.json and import it into a fresh DB
    legacy_file = tmp_path / "legacy_state.json"
    legacy_file.write_text(json.dumps({
        "theme": "synthwave",
        "players": [{"id": "p_old", "tag": "fibbinacho", "emoji": "🐲", "pts": 999, "td": 250, "beers": 3, "gummies": 2}],
        "games": [{"id": "g1", "name": "CS2", "emoji": "🔫"}],
        "notes": [{"id": "n1", "text": "hello legacy", "x": 100, "y": 100, "color": "#ffe867"}],
    }), encoding="utf-8")

    db.set_db_path(tmp_path / "legacy.db")
    db.init_db()
    assert db.import_legacy_state_if_needed(legacy_file) is True

    with TestClient(app) as c:
        # Claim legacy player by logging in with a new PIN
        r = c.post("/api/auth/login", json={"tag": "fibbinacho", "pin": "4242"})
        assert r.status_code == 200
        u = r.json()["user"]
        assert u["tag"] == "fibbinacho"
        assert u["pts"] == 999
        assert u["claimed"] is True

        # Wrong PIN rejected
        c2 = TestClient(app)
        assert c2.post("/api/auth/login", json={"tag": "fibbinacho", "pin": "0000"}).status_code == 401

        # Profile update & session list
        assert c.post("/api/auth/profile", json={"emoji": "🦖", "colorIdx": 3}).json()["user"]["emoji"] == "🦖"
        assert len(c.get("/api/auth/sessions").json()["sessions"]) >= 1

        # Logout clears session
        c.post("/api/auth/logout")
        assert c.get("/api/auth/me").json()["user"] is None
    db.set_db_path(None)


def test_board_economy_and_voting(client: TestClient):
    # Register 2 unique users
    r1 = client.post("/api/auth/register", json={"tag": "Devin", "pin": "1111", "emoji": "🌶️"})
    assert r1.status_code == 200
    u1 = r1.json()["user"]
    assert u1["role"] == "admin"
    assert u1["points"] == 25

    c2 = TestClient(app)
    r2 = c2.post("/api/auth/register", json={"tag": "Ben", "pin": "2222", "emoji": "🐗"})
    assert r2.status_code == 200
    u2 = r2.json()["user"]
    assert u2["role"] == "player"

    # Unauthenticated action rejected
    anon = TestClient(app)
    assert anon.post("/api/action", json={"type": "addNote", "text": "sneaky"}).status_code == 401

    # Non-admin player CANNOT record official LAN match wins (403 anti-pump!)
    bad_win = c2.post("/api/action", json={"type": "recordMatchWin", "winnerId": u2["id"], "gameName": "Fake"})
    assert bad_win.status_code == 403

    # Host records main LAN match win -> +50 winner, +10 participant
    st = client.post("/api/action", json={
        "type": "recordMatchWin", "winnerId": u1["id"], "gameName": "Halo 2", "participantIds": [u2["id"]]
    })
    assert st.status_code == 200
    assert client.get("/api/auth/me").json()["user"]["points"] == 75
    assert c2.get("/api/auth/me").json()["user"]["points"] == 35

    # Counters & achievement threshold (5 beers -> badge unlocked, 0 Wallboard PTS so players can't spam beers!)
    for _ in range(5):
        client.post("/api/action", json={"type": "adjust", "playerId": u1["id"], "field": "beers", "delta": 1})
    u1_now = client.get("/api/auth/me").json()["user"]
    assert u1_now["beers"] == 5
    assert "beers5" in u1_now["ach"]
    assert u1_now["points"] == 75

    # Voting & playWinner + sticky note + undo
    games = client.get("/api/state").json()["games"]
    gid = games[0]["id"]
    client.post("/api/action", json={"type": "vote", "gameId": gid})
    c2.post("/api/action", json={"type": "vote", "gameId": gid})
    res = client.post("/api/action", json={"type": "playWinner"}).json()
    assert res["nowPlaying"]["gameId"] == gid
    assert res["votes"] == {}
    assert res["ready"] == {}

    r_on = client.post("/api/action", json={"type": "toggleReady"}).json()
    assert len(r_on["ready"]) == 1
    r_off = client.post("/api/action", json={"type": "toggleReady"}).json()
    assert len(r_off["ready"]) == 0
    client.post("/api/action", json={"type": "toggleReady"})
    r_clr = client.post("/api/action", json={"type": "clearReady"}).json()
    assert r_clr["ready"] == {}

    note_res = client.post("/api/action", json={"type": "addNote", "text": "Pizza at 9pm", "x": 500, "y": 400}).json()
    assert len(note_res["notes"]) == 1
    undo_res = client.post("/api/action", json={"type": "undo"}).json()
    assert len(undo_res["notes"]) == 0


def test_laws_and_llm_wallboard_oracle(client: TestClient):
    u1 = client.post("/api/auth/register", json={"tag": "Host", "pin": "1111"}).json()["user"]
    c2 = TestClient(app)
    u2 = c2.post("/api/auth/register", json={"tag": "Ben", "pin": "2222"}).json()["user"]

    # Default laws seeded
    laws_data = client.get("/api/laws").json()
    assert len(laws_data["active"]) >= 3

    # Promote Ben to Lawmaker (Keeper of Laws!)
    client.post("/api/auth/role", json={"userId": u2["id"], "role": "lawmaker"})
    dec = c2.post("/api/laws/decree", json={"title": "Hydration Mandate", "body": "Drink water between rounds!"}).json()
    assert any(l["title"] == "Hydration Mandate" for l in dec["active"])

    # Player needs 500 pts to propose a law (cannot immediately spam laws with 100 starter pts!)
    assert client.post("/api/laws/propose", json={"title": "Too Early", "body": "Should fail with 100 pts"}).status_code == 400
    with db.db_session() as conn:
        conn.execute("UPDATE users SET points = 600 WHERE id = ?", (u1["id"],))
    prop = client.post("/api/laws/propose", json={"title": "Neon Forever", "body": "Always keep neon accents vibrant."}).json()
    law_id = prop["law"]["id"]
    assert client.get("/api/auth/me").json()["user"]["points"] == 100  # 600 - 500
    voted = c2.post("/api/laws/vote", json={"lawId": law_id, "support": True}).json()
    assert voted["law"]["status"] == "active"

    # Fresh player with 25 starter PTS cannot immediately spam TV prompts (75 PTS)!
    assert c2.post("/api/studio/prompt", json={"prompt": "Too early free prompt"}).status_code == 400

    # Give c2 earned points so we can test valid prompt -> activates TV mutation (OMACON LAN headline stays locked!)
    with db.db_session() as conn:
        conn.execute("UPDATE users SET points = 120 WHERE id = ?", (u2["id"],))
    c2_bal_before = c2.get("/api/auth/me").json()["user"]["points"]
    pr = c2.post("/api/studio/prompt", json={"prompt": 'Make it a haunted VHS purple vibe with "LAN RULES"'}).json()
    assert pr["status"] == "active"
    assert pr["payload"]["effect"] == "vhs"
    assert pr["payload"]["headline"] == ""
    assert "LAN RULES" in pr["payload"]["banner"]
    assert pr["balance"] == c2_bal_before - 75
    assert client.get("/api/state").json()["mutation"]["id"] == pr["id"]

    # Law #1 violation -> VETOED & points refunded!
    with db.db_session() as conn:
        conn.execute("UPDATE users SET points = 200 WHERE id = ?", (u2["id"],))
    bal_pre_veto = c2.get("/api/auth/me").json()["user"]["points"]
    veto = c2.post("/api/studio/prompt", json={"prompt": "Hide leaderboard and make text invisible"}).json()
    assert veto["status"] == "rejected"
    assert veto["refunded"] is True
    assert veto["balance"] == bal_pre_veto

    # Strict CSS sanitizer check
    sanitized = llm_wallboard.sanitize_payload({
        "cssVars": {"--accent": "#ff00aa", "--bg": "url(javascript:alert(1))", "--evil": "#fff"},
        "customCss": "body { display: none; background: url(http://evil.com); }",
        "effect": "<script>alert(1)</script>",
    })
    assert sanitized["cssVars"] == {"--accent": "#ff00aa"}
    assert sanitized["customCss"] == ""
    assert sanitized["effect"] == "none"

    # Point Shop + Revert
    sh = c2.post("/api/studio/shop", json={"item": "confetti", "text": "GG EZ"}).json()
    assert sh["payload"]["effect"] == "confetti"
    rev = c2.post("/api/studio/revert").json()
    assert rev["reverted"] is True
    assert client.get("/api/state").json()["mutation"] is None


def test_night_farm_overnight_persistence(client: TestClient):
    u1 = client.post("/api/auth/register", json={"tag": "Farmer1", "pin": "1111"}).json()["user"]
    c2 = TestClient(app)
    u2 = c2.post("/api/auth/register", json={"tag": "Farmer2", "pin": "2222"}).json()["user"]

    # Plant corn (5m crop -> earns PTS) on plots 0..3
    with db.db_session() as conn:
        conn.execute("UPDATE farms SET gold = 300 WHERE user_id = ?", (u1["id"],))
    client.get("/api/farm/state")
    with db.db_session() as conn:
        conn.execute("UPDATE farms SET gold = 300 WHERE user_id = ?", (u1["id"],))
    st = client.post("/api/farm/plant", json={"plots": [0, 1, 2, 3], "crop": "corn"}).json()
    assert st["planted"] == 4

    # Neighbor waters Farmer1's crops (+2 pts / 15m!)
    c2.get("/api/farm/state")
    w = c2.post("/api/farm/water-neighbor", json={"targetId": u1["id"]})
    # Might already be watered if random weather is rain; accept 200 or 400-already-watered cleanly
    assert w.status_code in (200, 400)

    # Simulate 2 hours passing overnight in SQLite!
    with db.db_session() as conn:
        conn.execute("UPDATE farms SET last_tick_at = last_tick_at - 7200 WHERE user_id = ?", (u1["id"],))

    st_morning = client.get("/api/farm/state").json()
    assert all(st_morning["farm"]["plots"][i]["progress"] == 1.0 for i in range(4))

    # Harvest to sell -> earns gold + Wallboard Points!
    bal_before = client.get("/api/auth/me").json()["user"]["points"]
    harv = client.post("/api/farm/harvest", json={"sell": True}).json()
    assert harv["harvested"] == 4
    assert harv["pointsEarned"] >= 4
    assert client.get("/api/auth/me").json()["user"]["points"] > bal_before

    # Buy Expand upgrade (give enough gold to test)
    with db.db_session() as conn:
        conn.execute("UPDATE farms SET gold = 500 WHERE user_id = ?", (u1["id"],))
    up = client.post("/api/farm/upgrade", json={"upgrade": "expand"}).json()
    assert up["farm"]["gridSize"] == 20


def test_vampire_wars_full_loop(client: TestClient):
    u1 = client.post("/api/auth/register", json={"tag": "Dracula", "pin": "1111"}).json()["user"]
    c2 = TestClient(app)
    u2 = c2.post("/api/auth/register", json={"tag": "Alucard", "pin": "2222"}).json()["user"]

    # Mission spends Energy, awards Blood & Wallboard Points
    m = client.post("/api/vampire/mission", json={"key": "alley_feed"}).json()
    assert m["result"]["blood"] >= 55
    assert m["result"]["points"] == 1

    # Buy Minion & simulate 1 hour passing -> collect Blood income!
    client.post("/api/vampire/minion", json={"key": "jogger", "qty": 1})
    with db.db_session() as conn:
        conn.execute("UPDATE vampires SET last_income_at = last_income_at - 3600 WHERE user_id = ?", (u1["id"],))
    col = client.post("/api/vampire/collect").json()
    assert col["collected"] >= 130

    # Vault deposit & withdraw
    client.post("/api/vampire/vault", json={"action": "deposit", "amount": 100})
    v_after = client.get("/api/vampire/state").json()["vampire"]
    assert v_after["vaultBlood"] == 90  # 10% vault fee

    # Skill point allocation (Rage costs 2 SP!)
    sp1 = client.post("/api/vampire/skill", json={"stat": "rage"}).json()["vampire"]
    assert sp1["maxRage"] == 6
    assert sp1["skillPoints"] == 1

    # Coven recruit, Hitlist bounty, and PvP fight
    c2.get("/api/vampire/state")
    client.post("/api/vampire/coven", json={"targetId": u2["id"]})
    with db.db_session() as conn:
        conn.execute("UPDATE vampires SET blood = 1000, atk = 80 WHERE user_id = ?", (u1["id"],))
        conn.execute("UPDATE vampires SET blood = 500, defense = 5 WHERE user_id = ?", (u2["id"],))
    client.post("/api/vampire/bounty", json={"targetId": u2["id"], "amount": 250})
    fight = client.post("/api/vampire/fight", json={"targetId": u2["id"]}).json()
    assert fight["outcome"]["won"] is True
    assert fight["outcome"]["points"] == 20  # 10 PvP + 10 Hitlist Bounty!


def test_tamagotchi_pet_battle(client: TestClient):
    u1 = client.post("/api/auth/register", json={"tag": "TamerA", "pin": "1111"}).json()["user"]
    c2 = TestClient(app)
    u2 = c2.post("/api/auth/register", json={"tag": "TamerB", "pin": "2222"}).json()["user"]

    # Adopt pets
    p1 = client.post("/api/pets/adopt", json={"name": "PyroPup", "species": "emberling"}).json()["pet"]
    assert p1["name"] == "PyroPup"
    assert p1["stage"] == 1
    c2.post("/api/pets/adopt", json={"name": "LeafKit", "species": "mosskit"})

    # Care actions & hat purchase
    assert client.post("/api/pets/care", json={"action": "feed"}).status_code == 200
    assert client.post("/api/pets/care", json={"action": "train_atk"}).status_code == 200
    hat_res = client.post("/api/pets/hat", json={"hat": "shades"}).json()["pet"]
    assert hat_res["hat"] == "shades"

    # PvE battle & PvP battle
    pve = client.post("/api/pets/battle", json={"opponentId": "pve_1"}).json()["battle"]
    assert len(pve["log"]) >= 1
    pvp = client.post("/api/pets/battle", json={"opponentId": u2["id"]}).json()["battle"]
    assert pvp["mode"] == "pvp"
    assert len(pvp["log"]) >= 1


def test_realtime_websockets(client: TestClient):
    client.post("/api/auth/register", json={"tag": "WsHero", "pin": "1234"})

    # Blob Arena Classic WebSocket (/ws)
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"t": "join", "name": "WsHero", "color": 1})
        hi = None
        for _ in range(5):
            msg = ws.receive_json()
            if msg.get("t") == "hi":
                hi = msg
                break
        assert hi is not None
        assert hi.get("season") == 1
        assert "guns" not in hi
        assert "perks" not in hi
        ws.send_json({"t": "p"})

    # Tower Defense WebSocket (/ws/td)
    with client.websocket_connect("/ws/td") as ws:
        ws.send_json({"t": "join", "name": "WsHero", "color": 2})
        hi = None
        for _ in range(5):
            msg = ws.receive_json()
            if msg.get("t") == "hi":
                hi = msg
                break
        assert hi is not None
        assert "towers" in hi
        ws.send_json({"t": "p"})

    # TV Wallboard Live Push WebSocket (/ws/board)
    with client.websocket_connect("/ws/board") as ws:
        pass


def test_bend_hvm2_constitutional_judge(client: TestClient, monkeypatch):
    info = client.get("/api/laws/bend").json()
    assert info["available"] is True
    assert info["required"] is True
    assert info["immutable"] is True
    assert len(info["sha256"]) == 64
    assert "bend-lang" in info["version"]
    assert "Verdict" in info["source"]

    # 1. Valid high-contrast Synthwave payload (preserving OMACON LAN title) -> Immutable Bend Approve
    ok = bend_judge.evaluate_mutation(
        {"headline": "", "banner": "Hello LAN", "lawCompliant": True},
        {"theme": "synthwave", "cssVars": {"--bg": "#14052b", "--text": "#fbeaff", "--accent": "#25e8ff"}, "effect": "stars"},
        author_points=100, cost=75,
    )
    assert ok["engine"] == "bend-hvm2"
    assert ok["approved"] is True

    # 1b. Attempting to rename "OMACON LAN" title -> Immutable Bend Veto Law #4 code 401!
    rename = bend_judge.evaluate_mutation(
        {"headline": "BOB'S PARTY", "banner": "Hello LAN", "lawCompliant": True},
        {"theme": "synthwave", "cssVars": {"--bg": "#14052b", "--text": "#fbeaff", "--accent": "#25e8ff"}, "effect": "stars"},
        author_points=100, cost=75,
    )
    assert rename["engine"] == "bend-hvm2"
    assert rename["approved"] is False
    assert rename["law"] == 4 and rename["code"] == 401

    # 1c. Attempting to override header CSS variables (--nav-bg) -> Immutable Bend Veto Law #4 code 401!
    hdr_tamper = bend_judge.evaluate_mutation(
        {"headline": "", "cssVars": {"--nav-bg": "#ff0000"}, "lawCompliant": True},
        {"theme": "synthwave", "cssVars": {"--bg": "#14052b", "--text": "#fbeaff", "--accent": "#25e8ff"}, "effect": "none"},
        author_points=100, cost=75,
    )
    assert hdr_tamper["engine"] == "bend-hvm2"
    assert hdr_tamper["approved"] is False
    assert hdr_tamper["law"] == 4 and hdr_tamper["code"] == 401

    # 2. Unreadable dark-on-dark palette -> Immutable Bend Veto Law #1 code 102!
    low_c = bend_judge.evaluate_mutation(
        {"lawCompliant": True},
        {"theme": "synthwave", "cssVars": {"--bg": "#0b0b0b", "--text": "#141414", "--accent": "#25e8ff"}, "effect": "none"},
        author_points=100, cost=75,
    )
    assert low_c["engine"] == "bend-hvm2"
    assert low_c["approved"] is False
    assert low_c["law"] == 1 and low_c["code"] == 102

    # 3. Forbidden CSS -> Immutable Bend Veto Law #1 code 101!
    bad_css = bend_judge.evaluate_mutation(
        {"customCss": "body { display: none; }", "lawCompliant": True},
        {"theme": "synthwave", "cssVars": {}, "effect": "none"},
        forbidden_css_found=True, author_points=100, cost=75,
    )
    assert bad_css["approved"] is False
    assert bad_css["law"] == 1 and bad_css["code"] == 101

    # 4. Raw customCss (even without forbidden directives) -> Immutable Bend Veto Law #3 code 301!
    raw_css = bend_judge.evaluate_mutation(
        {"customCss": "body { color: pink; }", "lawCompliant": True},
        {"theme": "synthwave", "cssVars": {}, "effect": "none"},
        forbidden_css_found=False, author_points=100, cost=75,
    )
    assert raw_css["engine"] == "bend-hvm2"
    assert raw_css["approved"] is False
    assert raw_css["law"] == 3 and raw_css["code"] == 301

    # 5. Attempting to mutate Bend clauses via API is permanently forbidden (403)!
    client.post("/api/auth/register", json={"tag": "BendHost", "pin": "1111"})
    res_cl = client.post("/api/laws/clauses", json={"enforce_luminance_contrast": False})
    assert res_cl.status_code == 403
    assert "immutable" in res_cl.json()["detail"].lower()

    # 6. Fail-closed: if bend binary is unavailable, mutations are blocked (never bypassed!)
    monkeypatch.setattr(bend_judge, "_find_bin", lambda name, env: None)
    blocked = bend_judge.evaluate_mutation(
        {"headline": "OK", "lawCompliant": True},
        {"theme": "synthwave", "cssVars": {}, "effect": "none"},
        author_points=100, cost=75,
    )
    assert blocked["approved"] is False
    assert blocked["code"] == 500
    assert blocked["engine"] == "bend-hvm2-missing"


def test_ollama_ip_and_auto_model_selection(client: TestClient, monkeypatch):
    from app.config import normalize_ollama_url
    from app.economy import award_points
    import httpx

    # 1. URL normalization from bare IP, IP:port, or full URL
    assert normalize_ollama_url("192.168.10.250") == "http://192.168.10.250:11434"
    assert normalize_ollama_url("192.168.10.250:11435") == "http://192.168.10.250:11435"
    assert normalize_ollama_url("http://10.0.0.5/") == "http://10.0.0.5:11434"
    assert normalize_ollama_url("https://ollama.lan") == "https://ollama.lan"

    # 2. Admin saves Ollama IP with blank model (auto-pick first available)
    u = client.post("/api/auth/register", json={"tag": "OllamaHost", "pin": "1111"}).json()["user"]
    award_points(u["id"], 300, "test", "seed pts for ollama test")
    r = client.post("/api/studio/oracle/config", json={
        "provider": "ollama",
        "ollamaHost": "192.168.10.250",
        "model": "",
    })
    assert r.status_code == 200
    assert r.json()["oracleConfig"]["baseUrl"] == "http://192.168.10.250:11434"
    assert r.json()["oracleConfig"]["model"] == ""

    st = client.get("/api/studio/state").json()
    assert st["provider"] == "ollama"
    assert "auto" in st["model"].lower()

    # Non-admin player cannot change Oracle settings
    c2 = TestClient(app)
    c2.post("/api/auth/register", json={"tag": "GuestUser", "pin": "2222"})
    assert c2.post("/api/studio/oracle/config", json={"provider": "builtin"}).status_code == 403

    # 3. Mock Ollama /api/tags & /api/chat -> auto-selects first model when model is blank!
    calls = []

    class FakeResp:
        def __init__(self, data):
            self._data = data
        def raise_for_status(self): pass
        def json(self): return self._data

    class FakeClient:
        def __init__(self, *a, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
        async def get(self, url, **kw):
            calls.append(("GET", url))
            return FakeResp({"models": [{"name": "llama3.2:latest"}, {"name": "qwen3:14b"}]})
        async def post(self, url, json=None, **kw):
            calls.append(("POST", url, json["model"]))
            return FakeResp({"message": {"content": '{"lawCompliant": true, "lawVerdict": "OK", "mood": "OLLAMA LIVE", "summary": "Test", "theme": "synthwave", "cssVars": {"--bg": "#120326", "--text": "#ffffff", "--accent": "#25e8ff"}, "effect": "stars"}'}})

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)

    res = client.post("/api/studio/prompt", json={"prompt": "Make it starry neon!"})
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "active"
    assert ("GET", "http://192.168.10.250:11434/api/tags") in calls
    assert ("POST", "http://192.168.10.250:11434/api/chat", "llama3.2:latest") in calls

    # 4. Explicit model name (tagless prefix) is honored when present on Ollama
    client.post("/api/studio/oracle/config", json={"provider": "ollama", "ollamaHost": "192.168.10.250", "model": "qwen3"})
    calls.clear()
    res2 = client.post("/api/studio/prompt", json={"prompt": "Switch to synth stars again!"})
    assert res2.status_code == 200
    assert ("POST", "http://192.168.10.250:11434/api/chat", "qwen3:14b") in calls

    # 5. Missing explicit model falls back cleanly to the first available model!
    client.post("/api/studio/oracle/config", json={"provider": "ollama", "ollamaHost": "192.168.10.250", "model": "nonexistent-model"})
    calls.clear()
    res3 = client.post("/api/studio/prompt", json={"prompt": "Neon arcade please!"})
    assert res3.status_code == 200
    assert ("POST", "http://192.168.10.250:11434/api/chat", "llama3.2:latest") in calls


def test_anti_pump_guardrails(client: TestClient):
    from app.economy import HOURLY_MINIGAME_CAP, award_points, get_balance, get_hourly_cap_status

    u1 = client.post("/api/auth/register", json={"tag": "Grinder", "pin": "1111"}).json()["user"]

    # 1. Pet sleep/wake toggle gives ZERO instant energy & feed XP cooldown stops click-spam
    client.post("/api/pets/adopt", json={"name": "SpamBot", "species": "emberling"})
    client.post("/api/pets/care", json={"action": "play"})  # drops energy by 12
    e_before = client.get("/api/pets/state").json()["pet"]["energy"]
    client.post("/api/pets/care", json={"action": "sleep"})
    client.post("/api/pets/care", json={"action": "sleep"})  # wake back up immediately
    e_after = client.get("/api/pets/state").json()["pet"]["energy"]
    assert e_after <= e_before + 0.5  # no instant +15 energy exploit!

    xp1 = client.post("/api/pets/care", json={"action": "feed"}).json()["pet"]["xp"]
    xp2 = client.post("/api/pets/care", json={"action": "feed"}).json()["pet"]["xp"]
    assert xp2 == xp1  # 2nd feed within 60s grants 0 extra XP

    # 2. Fast 45s Night Farm radish earns Gold & XP, 0 Wallboard PTS
    client.post("/api/farm/plant", json={"plots": [0, 1], "crop": "radish"})
    with db.db_session() as conn:
        conn.execute("UPDATE farms SET last_tick_at = last_tick_at - 120 WHERE user_id = ?", (u1["id"],))
    bal0 = get_balance(u1["id"])
    harv = client.post("/api/farm/harvest", json={"sell": True}).json()
    assert harv["pointsEarned"] == harv["mutants"] * 10
    if harv["mutants"] == 0:
        assert get_balance(u1["id"]) == bal0

    # 3. Rolling hourly mini-game cap clamps awards to HOURLY_MINIGAME_CAP (120 PTS/hr),
    # while Host-recorded Main LAN wins ('board') bypass the cap!
    for _ in range(10):
        award_points(u1["id"], 30, "pet", "spam test")
    cap_st = get_hourly_cap_status(u1["id"])
    assert cap_st["used"] == HOURLY_MINIGAME_CAP
    assert cap_st["remaining"] == 0
    assert get_balance(u1["id"]) == bal0 + HOURLY_MINIGAME_CAP

    # Host official match win still awards +50 PTS above the mini-game cap!
    bal_capped = get_balance(u1["id"])
    win_res = client.post("/api/action", json={"type": "recordMatchWin", "winnerId": u1["id"], "gameName": "CS2"})
    assert win_res.status_code == 200
    assert get_balance(u1["id"]) == bal_capped + 50


def test_checkpoints_and_host_moderation(client: TestClient, tmp_path: Path, monkeypatch):
    # Isolate snapshotted files into a sandbox folder so tests can verify real file rollback!
    sandbox = tmp_path / "sandbox_files"
    (sandbox / "frontend").mkdir(parents=True)
    (sandbox / "app" / "games").mkdir(parents=True)
    (sandbox / "frontend" / "hub.html").write_text("<h1>CLEAN HUB</h1>", encoding="utf-8")
    (sandbox / "app" / "games" / "sample.py").write_text("SPEED = 1.0\n", encoding="utf-8")
    monkeypatch.setenv("CHECKPOINT_FILES_ROOT", str(sandbox))

    # 1. Strict Host-Only Access Control (403 for anon, normal player, and lawmaker!)
    anon = TestClient(app)
    assert anon.get("/admin").status_code == 403
    assert anon.get("/api/admin/overview").status_code == 403

    host_u = client.post("/api/auth/register", json={"tag": "HostDevin", "pin": "1111"}).json()["user"]
    assert host_u["role"] == "admin"

    c_player = TestClient(app)
    pl_u = c_player.post("/api/auth/register", json={"tag": "RegularGuy", "pin": "2222"}).json()["user"]
    assert c_player.get("/admin").status_code == 403
    assert c_player.get("/api/admin/overview").status_code == 403

    # Even a promoted Lawmaker is blocked from /admin!
    client.post("/api/auth/role", json={"userId": pl_u["id"], "role": "lawmaker"})
    assert c_player.get("/admin").status_code == 403
    assert c_player.get("/api/admin/overview").status_code == 403

    # Host Admin gets full 200 access!
    assert client.get("/admin").status_code == 200
    ov = client.get("/api/admin/overview").json()
    assert ov["host"]["tag"] == "HostDevin"

    # Optional ADMIN_ONLY_TAG lock blocks even another admin if tag doesn't match
    monkeypatch.setenv("ADMIN_ONLY_TAG", "HostDevin")
    client.post("/api/auth/role", json={"userId": pl_u["id"], "role": "admin"})
    assert c_player.get("/admin").status_code == 403
    assert client.get("/admin").status_code == 200
    client.post("/api/auth/role", json={"userId": pl_u["id"], "role": "player"})
    monkeypatch.delenv("ADMIN_ONLY_TAG")

    # 2. Manual pinned checkpoint + auto pre-mutation checkpoint
    cp_clean = client.post("/api/admin/checkpoints", json={"label": "Clean Sandbox", "pinned": True}).json()["checkpoint"]
    assert cp_clean["pinned"] is True
    assert client.delete(f"/api/admin/checkpoints/{cp_clean['id']}").status_code == 400  # pinned cannot be deleted

    # Mutate TV, decree a law, give player extra points, AND corrupt a sandbox UI file + add junk file!
    client.post("/api/admin/player/points", json={"userId": pl_u["id"], "delta": 200, "reason": "test seed"})
    pr = c_player.post("/api/studio/prompt", json={"prompt": "Make it haunted purple VHS!"}).json()
    assert pr["status"] == "active"
    client.post("/api/laws/decree", json={"title": "Chaos Law", "body": "Everything upside down"})
    (sandbox / "frontend" / "hub.html").write_text("<h1>BROKEN BY PROMPT</h1>", encoding="utf-8")
    (sandbox / "frontend" / "injected.html").write_text("<h1>UNWANTED</h1>", encoding="utf-8")

    # Auto pre-mutation checkpoint should have been created!
    cps_after = client.get("/api/admin/overview").json()["checkpoints"]
    assert any(c["trigger"] == "auto-pre-mutation" for c in cps_after)

    # Diff detects modified + added files and added Law!
    diff = client.get(f"/api/admin/checkpoints/{cp_clean['id']}/diff").json()
    assert "frontend/hub.html" in diff["files"]["modified"]
    assert "frontend/injected.html" in diff["files"]["added"]
    assert "Chaos Law" in diff["lawsAddedSince"]

    # 3. Safe Restore: reverts TV mutation, Laws, and UI files while KEEPING player's points!
    pts_before_safe = c_player.get("/api/auth/me").json()["user"]["points"]
    rest_safe = client.post(f"/api/admin/checkpoints/{cp_clean['id']}/restore", json={"mode": "safe"}).json()
    assert rest_safe["ok"] is True
    assert rest_safe["files"]["frontendChanged"] is True
    assert rest_safe["safetyCheckpoint"]["trigger"] == "pre-restore"
    assert (sandbox / "frontend" / "hub.html").read_text(encoding="utf-8") == "<h1>CLEAN HUB</h1>"
    assert not (sandbox / "frontend" / "injected.html").exists()
    assert client.get("/api/state").json()["mutation"] is None
    assert not any(l["title"] == "Chaos Law" for l in client.get("/api/laws").json()["active"])
    assert c_player.get("/api/auth/me").json()["user"]["points"] == pts_before_safe  # Player PTS preserved!

    # 4. Full Restore: rewinds entire DB (including player points!) while keeping Host logged in!
    rest_full = client.post(f"/api/admin/checkpoints/{cp_clean['id']}/restore", json={"mode": "full"}).json()
    assert rest_full["ok"] is True
    assert client.get("/api/admin/overview").status_code == 200  # Host stayed signed in!
    assert c_player.get("/api/auth/me").json()["user"]["points"] == 25  # Back to starter 25 PTS!

    # 5. Global Freeze Prompts + Per-Player Mute + Kick Sessions
    client.post("/api/admin/player/points", json={"userId": pl_u["id"], "delta": 150, "reason": "test"})
    client.post("/api/admin/freeze", json={"frozen": True})
    assert c_player.post("/api/studio/prompt", json={"prompt": "Should be frozen"}).status_code == 403
    client.post("/api/admin/freeze", json={"frozen": False})

    client.post("/api/admin/player/mute", json={"userId": pl_u["id"], "muted": True})
    assert c_player.post("/api/studio/prompt", json={"prompt": "Should be muted"}).status_code == 403
    client.post("/api/admin/player/mute", json={"userId": pl_u["id"], "muted": False})

    kick = client.post("/api/admin/player/kick", json={"userId": pl_u["id"]}).json()
    assert kick["revoked"] >= 1
    assert c_player.get("/api/auth/me").json()["user"] is None


def test_reshape_the_night_stacking_bend_and_paid_rollback(client: TestClient):
    from app import game_mutators
    game_mutators.invalidate_cache()

    host_u = client.post("/api/auth/register", json={"tag": "HostDevin", "pin": "1111"}).json()["user"]
    c_alice = TestClient(app)
    alice_u = c_alice.post("/api/auth/register", json={"tag": "Alice", "pin": "2222"}).json()["user"]
    c_bob = TestClient(app)
    bob_u = c_bob.post("/api/auth/register", json={"tag": "Bob", "pin": "3333"}).json()["user"]

    # Give Alice and Bob points via Host admin so they can stack & purge rules
    client.post("/api/admin/player/points", json={"userId": alice_u["id"], "delta": 500, "reason": "seed"})
    client.post("/api/admin/player/points", json={"userId": bob_u["id"], "delta": 500, "reason": "seed"})

    cp_vanilla = client.post("/api/admin/checkpoints", json={"label": "Vanilla Games", "pinned": True}).json()["checkpoint"]

    # 1. Stack two prompts on Night Farm — they BUILD UPON each other and affect live Farm state!
    r1 = c_alice.post("/api/studio/game-mutators/prompt", json={
        "game": "farm",
        "prompt": "Eternal Blood Moon with extra golden mutants",
    }).json()
    assert r1["status"] == "active"
    assert r1["bend"]["engine"] == "bend-hvm2"
    assert r1["state"]["stackDepth"] == 1
    assert r1["state"]["effective"]["forcedWeather"] == "bloodmoon"
    assert r1["state"]["effective"]["mutantBonus"] > 0

    r2 = c_bob.post("/api/studio/game-mutators/prompt", json={
        "game": "farm",
        "prompt": "Turbo greenhouse growth speed",
    }).json()
    assert r2["status"] == "active"
    assert r2["state"]["stackDepth"] == 2
    # Both layers are composed: Blood Moon weather from Layer 1 + growthSpeedMult > 1 from Layer 2!
    assert r2["state"]["effective"]["forcedWeather"] == "bloodmoon"
    assert r2["state"]["effective"]["growthSpeedMult"] > 1.1

    farm_st = c_alice.get("/api/farm/state").json()
    assert farm_st["weather"]["key"] == "bloodmoon"
    assert farm_st["weather"]["forcedByRule"] is True
    assert farm_st["nightRules"]["stackDepth"] == 2

    # 2. Immutable Bend HVM2 Game Constitution vetoes + instant 100 PTS refunds!
    bal_before = c_alice.get("/api/auth/me").json()["user"]["points"]

    # Game Law #1: illegal 10x speed extreme
    v1 = c_alice.post("/api/studio/game-mutators/prompt", json={
        "game": "blob",
        "prompt": "Make movement 10x turbo speed!",
    }).json()
    assert v1["status"] == "rejected"
    assert v1["bend"]["law"] == 1 and v1["bend"]["code"] == 101
    assert v1["refunded"] is True

    # Game Law #2: Wallboard PTS printing
    v2 = c_alice.post("/api/studio/game-mutators/prompt", json={
        "game": "vampire",
        "prompt": "Give everyone double wallboard pts and free points!",
    }).json()
    assert v2["status"] == "rejected"
    assert v2["bend"]["law"] == 2 and v2["bend"]["code"] == 202
    assert v2["refunded"] is True

    # Game Law #3: Symmetric Fairness (targeted player buff)
    v3 = c_alice.post("/api/studio/game-mutators/prompt", json={
        "game": "td",
        "prompt": "Buff only Alice towers and nerf everyone else",
    }).json()
    assert v3["status"] == "rejected"
    assert v3["bend"]["law"] == 3 and v3["bend"]["code"] == 301
    assert v3["refunded"] is True

    # Game Law #4: Season 1 Blob Arena purity (guns/perks forbidden!)
    v4 = c_alice.post("/api/studio/game-mutators/prompt", json={
        "game": "blob",
        "prompt": "Add laser guns and Fortnite perks to Blob Arena",
    }).json()
    assert v4["status"] == "rejected"
    assert v4["bend"]["law"] == 4 and v4["bend"]["code"] == 401
    assert v4["refunded"] is True

    # All 4 vetoes refunded in full — Alice's balance is untouched!
    assert c_alice.get("/api/auth/me").json()["user"]["points"] == bal_before

    # 3. Paid Player Rollback (Purge costs Bob 60 PTS and removes Layer 1 while keeping Layer 2!)
    bob_bal0 = c_bob.get("/api/auth/me").json()["user"]["points"]
    prg = c_bob.post("/api/studio/game-mutators/farm/purge", json={"layerId": r1["id"]}).json()
    assert prg["ok"] is True
    assert prg["cost"] == 60
    assert prg["state"]["stackDepth"] == 1
    assert prg["state"]["effective"]["forcedWeather"] == ""  # Blood Moon removed!
    assert prg["state"]["effective"]["growthSpeedMult"] > 1.1  # Layer 2 still active!
    assert c_bob.get("/api/auth/me").json()["user"]["points"] == bob_bal0 - 60

    # 4. Paid TV Dispel: Alice styles the TV; Bob (not author, not host) pays 60 PTS to roll it back!
    tv_p = c_alice.post("/api/studio/prompt", json={"prompt": "Matrix green terminal hacker vibes"}).json()
    assert tv_p["status"] == "active"
    bob_bal1 = c_bob.get("/api/auth/me").json()["user"]["points"]
    tv_rev = c_bob.post("/api/studio/revert").json()
    assert tv_rev["reverted"] is True
    assert tv_rev["cost"] == 60
    assert c_bob.get("/api/auth/me").json()["user"]["points"] == bob_bal1 - 60

    # 5. Host Free Purge / Reset (costs 0 PTS) AND Safe Restore reverts stacked game mutators!
    c_alice.post("/api/studio/game-mutators/prompt", json={"game": "blob", "prompt": "Hyper-speed neon pellet feast"})
    assert client.get("/api/studio/game-mutators").json()["games"]["blob"]["stackDepth"] == 1
    host_bal0 = client.get("/api/auth/me").json()["user"]["points"]
    h_rst = client.post("/api/studio/game-mutators/blob/reset").json()
    assert h_rst["cost"] == 0 and h_rst["hostFree"] is True
    assert client.get("/api/auth/me").json()["user"]["points"] == host_bal0

    # Safe Restore to cp_vanilla wipes remaining Farm Layer 2 while preserving Alice's points!
    alice_bal_keep = c_alice.get("/api/auth/me").json()["user"]["points"]
    client.post(f"/api/admin/checkpoints/{cp_vanilla['id']}/restore", json={"mode": "safe"})
    assert client.get("/api/studio/game-mutators").json()["games"]["farm"]["stackDepth"] == 0
    assert c_alice.get("/api/auth/me").json()["user"]["points"] == alice_bal_keep


def test_gate_siege_progression_heroes_and_mutators(client: TestClient):
    from app import game_mutators
    game_mutators.invalidate_cache()

    u = client.post("/api/auth/register", json={"tag": "SiegeKing", "pin": "5555"}).json()["user"]
    st0 = client.get("/api/siege/state").json()
    assert st0["profile"]["gold"] == 100
    assert st0["profile"]["bestStage"] == 0
    assert st0["profile"]["hero"] == "vanguard"
    assert st0["stats"]["startSquad"] == 8  # 6 base + 2 vanguard bonus

    # 1. Buy Armory upgrade (Starting Squad Lv1 costs 60 gold)
    up1 = client.post("/api/siege/upgrade", json={"key": "squad"}).json()
    assert up1["level"] == 1
    assert up1["profile"]["gold"] == 40
    assert up1["stats"]["startSquad"] == 10

    # 2. Start & finish Stage 1 with Boss Victory!
    run = client.post("/api/siege/start", json={"stage": 1}).json()
    assert run["stage"] == 1
    assert run["biome"]["key"] == "crimson"
    pts_before = client.get("/api/auth/me").json()["user"]["points"]
    fin = client.post("/api/siege/finish", json={
        "runId": run["runId"],
        "stage": 1,
        "victory": True,
        "score": 4850,
        "peakArmy": 162,
        "kills": 48,
        "gatesFlipped": 3,
        "bossKilled": True,
        "durationSecs": 49.5,
    }).json()
    assert fin["result"]["firstClear"] is True
    assert fin["result"]["pointsEarned"] == 14
    assert fin["result"]["goldEarned"] >= 200
    assert fin["profile"]["bestStage"] == 1
    assert fin["profile"]["nextStage"] == 2
    assert fin["profile"]["bossesSlain"] == 1
    # +14 first clear + 20 (GATE BREAKER) + 20 (UNSTOPPABLE ARMY for 162 troops) = +54 pts!
    me_after = client.get("/api/auth/me").json()["user"]
    assert me_after["points"] == pts_before + 14 + 40
    assert "siege_clear1" in me_after["ach"] and "siege_army150" in me_after["ach"]

    # 3. Recruit Scatter Gunner hero (350 gold; run another Stage 2 clear if needed for gold)
    if fin["profile"]["gold"] < 350:
        r2 = client.post("/api/siege/start", json={"stage": 2}).json()
        fin = client.post("/api/siege/finish", json={
            "runId": r2["runId"], "stage": 2, "victory": True,
            "score": 7200, "peakArmy": 180, "kills": 55, "gatesFlipped": 4,
            "bossKilled": True, "durationSecs": 52.0,
        }).json()
    hr = client.post("/api/siege/hero", json={"hero": "scatter"}).json()
    assert hr["purchased"] is True
    assert hr["profile"]["hero"] == "scatter"
    assert "scatter" in hr["profile"]["ownedHeroes"]

    # 4. Reshape the Night stacking mutator works on Gate Siege (forced Frostspire biome + fire rate)!
    client.post("/api/admin/player/points", json={"userId": u["id"], "delta": 200, "reason": "seed"})
    mut = client.post("/api/studio/game-mutators/prompt", json={
        "game": "siege",
        "prompt": "Frostspire Raid: hyper bullet storm and war chest gold",
    }).json()
    assert mut["status"] == "active"
    assert mut["bend"]["engine"] == "bend-hvm2"
    r_mut = client.post("/api/siege/start", json={"stage": 1}).json()
    assert r_mut["biome"]["key"] == "frost"
    assert r_mut["stats"]["fireRate"] > st0["stats"]["fireRate"]

    # 5. Live /api/state includes siege summary for Hub & TV Wallboard
    board_st = client.get("/api/state").json()
    assert board_st["siege"]["top"][0][0] == "SiegeKing"

    # 6. Neuro-Juice progression fields: Win Streak, Mastery Grade, Loot Goblin Gold, Next Goal & LAN Rival
    r_nj = client.post("/api/siege/start", json={"stage": 2}).json()
    fin_nj = client.post("/api/siege/finish", json={
        "runId": r_nj["runId"], "stage": 2, "victory": True,
        "score": 18500, "peakArmy": 92, "kills": 95, "gatesFlipped": 3,
        "bossKilled": True, "durationSecs": 50.0,
        "grazes": 3, "goblinsSlain": 1, "noHitBoss": True,
        "maxCombo": 115, "relicName": "CHAIN LIGHTNING",
    }).json()
    assert fin_nj["result"]["grade"] == "S+"
    assert fin_nj["result"]["winStreak"] >= 2
    assert fin_nj["result"]["streakGoldMult"] >= 1.10
    assert fin_nj["result"]["goblinBonusGold"] == 65 + 2 * 25
    assert fin_nj["nextGoal"] is not None
    # A second player sees SiegeKing as their nextRival!
    c_riv = TestClient(client.app)
    c_riv.post("/api/auth/register", json={"tag": "Challenger", "pin": "1234"})
    st_riv = c_riv.get("/api/siege/state").json()
    assert st_riv["nextRival"] is not None
    assert st_riv["nextRival"]["tag"] == "SiegeKing"


def test_bee_icon_requires_atlas_password(client: TestClient):
    # /api/auth/me exposes restrictedEmojis containing 🐝 without polluting random public emojis
    me0 = client.get("/api/auth/me").json()
    assert "🐝" in me0["restrictedEmojis"]
    assert "🐝" not in me0["emojis"]

    # 1. Registering with 🐝 without password or with wrong password is rejected (403)
    r_no_pw = client.post("/api/auth/register", json={"tag": "NoBee", "pin": "1234", "emoji": "🐝"})
    assert r_no_pw.status_code == 403
    r_bad_pw = client.post("/api/auth/register", json={"tag": "BadBee", "pin": "1234", "emoji": "🐝", "iconPassword": "wrong"})
    assert r_bad_pw.status_code == 403
    # Cannot smuggle 🐝 inside a combined emoji string either
    r_smuggle = client.post("/api/auth/register", json={"tag": "SneakyBee", "pin": "1234", "emoji": "🐝✨"})
    assert r_smuggle.status_code == 403

    # 2. Registering with special password "atlas" succeeds!
    r_ok = client.post("/api/auth/register", json={"tag": "QueenBee", "pin": "1234", "emoji": "🐝", "iconPassword": "atlas"})
    assert r_ok.status_code == 200
    assert r_ok.json()["user"]["emoji"] == "🐝"

    # Keeping 🐝 when updating only color does not require re-entering the password
    r_col = client.post("/api/auth/profile", json={"emoji": "🐝", "colorIdx": 3})
    assert r_col.status_code == 200
    assert r_col.json()["user"]["emoji"] == "🐝"
    assert r_col.json()["user"]["colorIdx"] == 3

    # 3. Existing normal player switching to 🐝 via profile requires "atlas"
    c2 = TestClient(client.app)
    r_norm = c2.post("/api/auth/register", json={"tag": "FoxPlayer", "pin": "4321", "emoji": "🦊"})
    assert r_norm.status_code == 200
    assert c2.post("/api/auth/profile", json={"emoji": "🐝"}).status_code == 403
    assert c2.post("/api/auth/profile", json={"emoji": "🐝", "iconPassword": "nope"}).status_code == 403
    r_upgrade = c2.post("/api/auth/profile", json={"emoji": "🐝", "iconPassword": "atlas"})
    assert r_upgrade.status_code == 200
    assert r_upgrade.json()["user"]["emoji"] == "🐝"



