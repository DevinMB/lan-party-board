"""Blob Arena (Season 1 Classic): pure agar.io-style game for OMACON LAN Hub.

No guns, no Fortnite, no perks — just eat dots, grow, split, eject, and swallow smaller blobs!
The server runs the 20Hz simulation over FastAPI WebSockets (/ws) and banks scores + LAN Points.
"""
import asyncio
import json
import math
import random
import threading
import time

from app import game_mutators, ws_bridge as ws

W = H = 2400               # arena size in world units
TICK = 1 / 20              # simulation + broadcast rate
ROUND_SECS = 300
BREAK_SECS = 12
FOOD_COUNT = 320
START_MASS = 20
MIN_SPLIT = 36             # a cell needs this much mass to split or eject
MAX_CELLS = 8
MAX_CELL_MASS = 4500       # keeps growth sane and tick fast
MERGE_SECS = 14
EJECT_COST, EJECT_MASS = 14, 11
EAT_RATIO = 1.25           # must be 25% heavier to eat another player
BOT_FILL = 5               # bots top up the arena to this many blobs
MAX_HUMANS = 24
NAME_MAX = 22
GRID = 120                 # food spatial-hash cell size
# keep in sync with COLORS in game.html and app/auth.py
COLORS = ["#00d8ff", "#ff2e63", "#ffb020", "#7dff6a", "#b06bff", "#ff7ad9",
          "#25e8b0", "#ff7a00", "#5b8cff", "#ffe14d", "#ff4d4d", "#9cff2e"]
BOT_NAMES = ["Blinky", "Glorp", "Sir Blob", "Goo Fighter", "Mr. Wobble", "Jellybean", "Splat", "Gloop"]


def radius(m):
    return 6 * math.sqrt(m)


def speed(m):
    return 520 * m ** -0.3


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


class Cell:
    __slots__ = ("id", "owner", "x", "y", "m", "r", "vx", "vy", "merge_at")

    def __init__(self, cid, owner, x, y, m, vx=0.0, vy=0.0, merge_at=0.0):
        self.id, self.owner, self.x, self.y, self.m, self.r = cid, owner, x, y, m, radius(m)
        self.vx, self.vy, self.merge_at = vx, vy, merge_at


class Player:
    def __init__(self, pid, name, color, conn=None):
        self.id, self.name, self.color, self.conn = pid, name, color, conn
        self.bot = conn is None
        self.cells = []
        self.dx = self.dy = 0.0       # stick, length <= 1
        self.lx, self.ly = 1.0, 0.0   # last non-zero stick direction (for split/eject)
        self.split = self.eject = False
        self.pts = 0.0                # mass eaten this round, banked to the board at round end / on leave
        self.kills = 0                # whole players eaten this round
        self.killer = None            # Player who ate our last cell
        self.reported = set()         # achievements already sent to the board from this connection
        self.eaten_by = None          # name of whoever ate our last cell
        self.cam = (W / 2, H / 2)
        self.ai_at = 0.0
        self.respawn_at = 0.0

    def mass(self):
        return sum(c.m for c in self.cells)

    def centroid(self):
        m = self.mass()
        if not m:
            return self.cam
        return (sum(c.x * c.m for c in self.cells) / m, sum(c.y * c.m for c in self.cells) / m)


class Game:
    def __init__(self):
        self.lock = threading.Lock()
        self.players = {}
        self.ejected = []             # [x, y, vx, vy, color, born, owner]
        self.phase = "idle"           # idle -> play -> break -> play ...
        self.ends_at = 0.0
        self.round = 0
        self.results = []
        self.last_winner = None
        self._ids = 0
        self._force_slow = True
        self._announce = []
        self._feats = []
        self.on_announce = lambda round_no, winner, earned: None
        self.on_achieve = lambda name, key: None
        self.summary = self._summary(time.time())
        self._reset_food()

    def _id(self):
        self._ids += 1
        return self._ids

    # ---- food (spatial hash) ----
    def _target_food_count(self):
        eff = game_mutators.get_effective_fast("blob")
        return max(160, min(640, round(FOOD_COUNT * float(eff.get("foodDensity", 1.0)))))

    def _reset_food(self):
        self.food, self.grid = [], {}
        for i in range(self._target_food_count()):
            self.food.append(None)
            self._place_food(i)

    def _sync_food_density(self):
        want = self._target_food_count()
        cur = len(self.food)
        if want > cur:
            for i in range(cur, min(want, cur + 16)):
                self.food.append(None)
                self._place_food(i)
        elif want < cur:
            for _ in range(min(cur - want, 16)):
                idx = len(self.food) - 1
                old = self.food.pop()
                if old:
                    self.grid.get((int(old[0] // GRID), int(old[1] // GRID)), set()).discard(idx)

    def _place_food(self, i):
        old = self.food[i]
        if old:
            self.grid[(int(old[0] // GRID), int(old[1] // GRID))].discard(i)
        f = [random.uniform(20, W - 20), random.uniform(20, H - 20), random.randrange(len(COLORS))]
        self.food[i] = f
        self.grid.setdefault((int(f[0] // GRID), int(f[1] // GRID)), set()).add(i)

    def _food_near(self, x, y, r):
        for gx in range(int((x - r) // GRID), int((x + r) // GRID) + 1):
            for gy in range(int((y - r) // GRID), int((y + r) // GRID) + 1):
                yield from list(self.grid.get((gx, gy), ()))

    # ---- players ----
    def humans(self):
        return [p for p in self.players.values() if not p.bot]

    def join(self, conn, name, color):
        with self.lock:
            if len(self.humans()) >= MAX_HUMANS:
                return None
            p = Player(self._id(), name, color, conn)
            self.players[p.id] = p
            now = time.time()
            if self.phase == "idle":
                self._start_round(now)
            elif self.phase == "play":
                self._spawn(p)
            self._force_slow = True
            return p

    def leave(self, p):
        with self.lock:
            self.players.pop(p.id, None)
            if p.pts >= 1:
                self._announce.append((self.round, None, [[p.name, round(p.pts)]]))
            if not self.humans():
                self.players.clear()
                self.ejected = []
                self.phase = "idle"
            self._force_slow = True

    def command(self, p, msg):
        with self.lock:
            t = msg.get("t")
            if t == "in":
                x, y = msg.get("x"), msg.get("y")
                if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
                    return
                d = math.hypot(x, y)
                if d > 1:
                    x, y = x / d, y / d
                p.dx, p.dy = float(x), float(y)
                if d > 0.05:
                    n = math.hypot(x, y)
                    p.lx, p.ly = x / n, y / n
            elif t == "split":
                p.split = True
            elif t == "eject":
                p.eject = True
            elif t == "spawn" and self.phase == "play" and not p.cells:
                self._spawn(p)

    def _feat(self, p, key):
        if not p.bot and key not in p.reported:
            p.reported.add(key)
            self._feats.append((p, key))

    def _spawn(self, p):
        cells = [c for q in self.players.values() for c in q.cells]
        best, best_d = (W / 2, H / 2), -1
        for _ in range(12):
            x, y = random.uniform(150, W - 150), random.uniform(150, H - 150)
            d = min((math.hypot(c.x - x, c.y - y) - radius(c.m) for c in cells if c.m > START_MASS), default=1e9)
            if d > best_d:
                best, best_d = (x, y), d
        p.cells = [Cell(self._id(), p, best[0], best[1], START_MASS)]
        p.eaten_by = p.killer = None
        p.cam = best

    # ---- rounds ----
    def _start_round(self, now):
        self.round += 1
        self.phase, self.ends_at = "play", now + ROUND_SECS
        self.ejected = []
        self._reset_food()
        for p in list(self.players.values()):
            p.cells = []
            p.pts = 0.0
            p.kills = 0
            self._spawn(p)
        self._force_slow = True

    def _end_round(self, now):
        ranked = sorted(self.players.values(), key=lambda p: -p.mass())
        self.results = [[p.name, COLORS[p.color], round(p.mass()), p.bot] for p in ranked[:5] if p.cells]
        winner = None
        if self.results:
            name, color, mass, bot = self.results[0]
            self.last_winner = {"name": name, "color": color, "mass": mass, "bot": bot, "round": self.round}
            winner = [name, bot]
        earned = sorted(
            ([p.name, round(p.pts)] for p in self.players.values() if not p.bot and p.pts >= 1),
            key=lambda e: -e[1],
        )
        for p in self.players.values():
            p.pts = 0.0
        self._announce.append((self.round, winner, earned))
        self.phase, self.ends_at = "break", now + BREAK_SECS
        self._force_slow = True

    def _manage_bots(self, now):
        bots = [p for p in self.players.values() if p.bot]
        want = max(0, BOT_FILL - len(self.humans()))
        while len(bots) > want:
            self.players.pop(bots.pop().id)
            self._force_slow = True
        used = {p.name for p in bots}
        while len(bots) < want:
            name = next((n for n in BOT_NAMES if n not in used), "Blob")
            used.add(name)
            b = Player(self._id(), name, random.randrange(len(COLORS)))
            self.players[b.id] = b
            self._spawn(b)
            bots.append(b)
            self._force_slow = True
        for b in bots:
            if not b.cells and now >= b.respawn_at:
                self._spawn(b)

    def _think(self, b, now, cells):
        """Bot brain: run from anything big, chase anything small, otherwise graze."""
        if now < b.ai_at or not b.cells:
            return
        b.ai_at = now + 0.25 + random.random() * 0.2
        me = max(b.cells, key=lambda c: c.m)
        fx = fy = 0.0
        prey, prey_d = None, 1e9
        for c in cells:
            if c.owner is b:
                continue
            dx, dy = c.x - me.x, c.y - me.y
            d = math.hypot(dx, dy) or 1
            if d > 650:
                continue
            if c.m >= EAT_RATIO * me.m and d < 380 + radius(c.m):
                w = 1 / max(d - radius(c.m), 20)
                fx -= dx / d * w
                fy -= dy / d * w
            elif me.m >= EAT_RATIO * c.m and d < prey_d:
                prey, prey_d = c, d
        if fx or fy:
            margin = 200
            fx += (me.x < margin) * 0.02 - (me.x > W - margin) * 0.02
            fy += (me.y < margin) * 0.02 - (me.y > H - margin) * 0.02
            tx, ty = fx, fy
        elif prey:
            tx, ty = prey.x - me.x, prey.y - me.y
            if prey.m * 2.6 < me.m and prey_d < 240 and random.random() < 0.25:
                b.split = True
        else:
            near = min(
                (((self.food[i][0] - me.x) ** 2 + (self.food[i][1] - me.y) ** 2, i)
                 for i in self._food_near(me.x, me.y, 360)),
                default=None,
            )
            if near:
                f = self.food[near[1]]
                tx, ty = f[0] - me.x, f[1] - me.y
            else:
                tx, ty = W / 2 - me.x + random.uniform(-400, 400), H / 2 - me.y + random.uniform(-400, 400)
        d = math.hypot(tx, ty) or 1
        b.dx, b.dy = tx / d * 0.92, ty / d * 0.92
        b.lx, b.ly = tx / d, ty / d

    # ---- simulation ----
    def step(self, dt, now):
        if self.phase == "idle":
            return
        if self.phase == "break":
            if now >= self.ends_at:
                self._start_round(now)
            return
        if now >= self.ends_at:
            return self._end_round(now)
        self._manage_bots(now)
        self._sync_food_density()
        nr_eff = game_mutators.get_effective_fast("blob")
        speed_mult = float(nr_eff.get("speedMult", 1.0))
        pellet_mass = float(nr_eff.get("pelletMass", 1.0))
        merge_mult = float(nr_eff.get("mergeTimeMult", 1.0))
        players = list(self.players.values())
        cells = [c for p in players for c in p.cells]
        for b in players:
            if b.bot:
                self._think(b, now, cells)

        for p in players:
            if p.split:
                p.split = False
                for c in sorted(p.cells, key=lambda c: -c.m):
                    if len(p.cells) >= MAX_CELLS:
                        break
                    if c.m >= MIN_SPLIT:
                        c.m /= 2
                        c.r = radius(c.m)
                        c.merge_at = now + (MERGE_SECS + c.m * 0.01) * merge_mult
                        v = 1100
                        n = Cell(
                            self._id(), p,
                            c.x + p.lx * radius(c.m), c.y + p.ly * radius(c.m),
                            c.m, p.lx * v, p.ly * v, c.merge_at,
                        )
                        p.cells.append(n)
            if p.eject:
                p.eject = False
                for c in p.cells:
                    if c.m >= MIN_SPLIT and len(self.ejected) < 150:
                        c.m -= EJECT_COST
                        r = radius(c.m) + 10
                        self.ejected.append([c.x + p.lx * r, c.y + p.ly * r, p.lx * 900, p.ly * 900, p.color, now, p])
        cells = [c for p in players for c in p.cells]

        drag = math.exp(-5 * dt)
        for p in players:
            if not p.cells:
                continue
            cx, cy = p.centroid()
            for c in p.cells:
                sp = speed(c.m) * speed_mult
                mx, my = p.dx * sp, p.dy * sp
                if len(p.cells) > 1:
                    ddx, ddy = cx - c.x, cy - c.y
                    d = math.hypot(ddx, ddy)
                    if d > 1:
                        pull = min(d * 2, sp * 0.4)
                        mx += ddx / d * pull
                        my += ddy / d * pull
                c.x += (mx + c.vx) * dt
                c.y += (my + c.vy) * dt
                c.vx *= drag
                c.vy *= drag
                c.r = radius(c.m)
                c.x, c.y = clamp(c.x, c.r / 2, W - c.r / 2), clamp(c.y, c.r / 2, H - c.r / 2)

        for e in self.ejected:
            e[0] = clamp(e[0] + e[2] * dt, 10, W - 10)
            e[1] = clamp(e[1] + e[3] * dt, 10, H - 10)
            e[2] *= drag
            e[3] *= drag

        cells.sort(key=lambda c: c.x)
        maxr = max((c.r for c in cells), default=0)
        n = len(cells)
        for i in range(n):
            a = cells[i]
            for j in range(i + 1, n):
                if a.m <= 0:
                    break
                b = cells[j]
                ra, rb = a.r, b.r
                dx, dy = b.x - a.x, b.y - a.y
                if dx > ra + maxr:
                    break
                if b.m <= 0 or abs(dx) > ra + rb or abs(dy) > ra + rb:
                    continue
                d = math.hypot(dx, dy)
                big, small = (a, b) if a.m >= b.m else (b, a)
                if a.owner is b.owner:
                    if now < a.merge_at or now < b.merge_at:
                        overlap = ra + rb - d
                        if overlap > 0:
                            if d < 0.01:
                                dx, dy, d = random.uniform(-1, 1), random.uniform(-1, 1), 1
                            ka, kb = b.m / (a.m + b.m), a.m / (a.m + b.m)
                            a.x -= dx / d * overlap * ka
                            a.y -= dy / d * overlap * ka
                            b.x += dx / d * overlap * kb
                            b.y += dy / d * overlap * kb
                    elif d < big.r:
                        big.m = min(MAX_CELL_MASS, big.m + small.m)
                        small.m = 0
                elif big.m >= EAT_RATIO * small.m and d < big.r - small.r * 0.4:
                    big.m = min(MAX_CELL_MASS, big.m + small.m)
                    big.owner.pts += small.m
                    if small.m >= 300:
                        self._feat(big.owner, "slayer")
                    small.m = 0
                    small.owner.eaten_by = big.owner.name
                    small.owner.killer = big.owner
                else:
                    continue
                big.r = radius(big.m)
                maxr = max(maxr, big.r)

        buckets = {}
        for k, e in enumerate(self.ejected):
            if now - e[5] > 0.3:
                buckets.setdefault((int(e[0] // GRID), int(e[1] // GRID)), []).append(k)
        gone = set()
        for c in cells:
            if c.m <= 0:
                continue
            r = c.r
            for i in self._food_near(c.x, c.y, r):
                f = self.food[i]
                if (f[0] - c.x) ** 2 + (f[1] - c.y) ** 2 < r * r:
                    c.m = min(MAX_CELL_MASS, c.m + pellet_mass)
                    c.owner.pts += 1
                    self._place_food(i)
            if buckets:
                for gx in range(int((c.x - r) // GRID), int((c.x + r) // GRID) + 1):
                    for gy in range(int((c.y - r) // GRID), int((c.y + r) // GRID) + 1):
                        for k in buckets.get((gx, gy), ()):
                            e = self.ejected[k]
                            if k not in gone and (e[0] - c.x) ** 2 + (e[1] - c.y) ** 2 < r * r:
                                c.m = min(MAX_CELL_MASS, c.m + EJECT_MASS)
                                if e[6] is not c.owner:
                                    c.owner.pts += EJECT_MASS
                                gone.add(k)
            if c.m > 100:
                c.m -= c.m * 0.002 * dt
            c.r = radius(c.m)
        self.ejected = [e for k, e in enumerate(self.ejected) if k not in gone and now - e[5] < 45]

        for p in players:
            had = bool(p.cells)
            p.cells = [c for c in p.cells if c.m > 0]
            if p.cells:
                p.cam = p.centroid()
                if p.mass() >= 1000:
                    self._feat(p, "mega")
            elif had:
                p.respawn_at = now + 3
                self._force_slow = True
                k = p.killer
                if k is not None and k is not p:
                    k.kills += 1
                    self._feat(k, "kill1")
                    if k.kills >= 5:
                        self._feat(k, "kill5")
                    if k.bot:
                        self._feat(p, "botfood")

    # ---- view & broadcast ----
    def _view(self, p):
        cx, cy = p.cam
        v = 420 + 24 * math.sqrt(max(p.mass(), START_MASS))
        for c in p.cells:
            v = max(v, abs(c.x - cx) + c.r + 120, abs(c.y - cy) + c.r + 120)
        return cx, cy, v

    def _slow_info(self, now):
        ranked = sorted((p for p in self.players.values() if p.cells), key=lambda p: -p.mass())
        info = {
            "ph": self.phase, "end": self.ends_at, "now": now, "round": self.round, "res": self.results,
            "pl": {p.id: [p.name, p.color, p.bot] for p in self.players.values()},
            "lb": [[p.id, round(p.mass())] for p in ranked[:10]],
            "mm": [[p.id, round(x), round(y), round(radius(p.mass()))] for p in ranked for x, y in [p.centroid()]],
            "nr": game_mutators.get_game_state_fast("blob"),
        }
        return info, {p.id: i + 1 for i, p in enumerate(ranked)}

    def _broadcast(self, now, slow):
        if slow:
            info, ranks = self._slow_info(now)
        humans = self.humans()
        if not humans:
            return
        allc = [(c.x, c.y, c.r, [c.id, round(c.x), round(c.y), round(c.r), q.id])
                for q in self.players.values() for c in q.cells]
        food = [[round(f[0]), round(f[1]), f[2]] for f in self.food]
        ej = [(e[0], e[1], [round(e[0]), round(e[1]), e[4]]) for e in self.ejected]
        for p in humans:
            cx, cy, v = self._view(p)
            pad = v + 60
            msg = {
                "t": "s", "v": round(v), "cx": round(cx), "cy": round(cy), "alive": bool(p.cells),
                "c": [enc for x, y, r, enc in allc if abs(x - cx) < pad + r and abs(y - cy) < pad + r],
                "f": [food[i] for i in self._food_near(cx, cy, pad)],
                "e": [enc for x, y, enc in ej if abs(x - cx) < pad and abs(y - cy) < pad],
            }
            if not p.cells:
                msg["by"] = p.eaten_by
            if slow:
                msg.update(info)
                msg["rk"] = ranks.get(p.id, 0)
                msg["mass"] = round(p.mass())
                msg["pts"] = round(p.pts)
            p.conn.push(json.dumps(msg, separators=(",", ":"), ensure_ascii=False).encode())

    def _summary(self, now):
        ranked = sorted((p for p in self.players.values() if p.cells), key=lambda p: -p.mass())
        people = sorted(self.humans(), key=lambda p: -p.mass())
        return {
            "phase": self.phase, "round": self.round, "endsAt": self.ends_at, "season": 1,
            "map": "🫧 Classic Arena",
            "humans": len(people), "bots": sum(p.bot for p in self.players.values()),
            "people": [[p.name, COLORS[p.color], round(p.mass()), bool(p.cells)] for p in people],
            "top": [[p.name, COLORS[p.color], round(p.mass()), p.bot] for p in ranked[:8]],
            "results": self.results, "last": self.last_winner,
        }

    def run(self):
        last = time.time()
        slow_at = 0.0
        while True:
            now = time.time()
            dt = min(now - last, 0.1)
            last = now
            with self.lock:
                self.step(dt, now)
                slow = self._force_slow or now >= slow_at
                if slow:
                    self._force_slow = False
                    slow_at = now + 1
                    self.summary = self._summary(now)
                self._broadcast(now, slow)
                announce, self._announce = self._announce, []
                feats, self._feats = self._feats, []
            for args in announce:
                try:
                    self.on_announce(*args)
                except Exception as e:
                    print("announce failed:", e, flush=True)
            for p, key in feats:
                try:
                    label = self.on_achieve(p.name, key)
                except Exception as e:
                    print("achievement failed:", e, flush=True)
                    continue
                if label and p.conn:
                    p.conn.push(json.dumps({"t": "ach", "label": label}, ensure_ascii=False).encode())
            time.sleep(max(0.0, TICK - (time.time() - now)))


game = Game()
resolve_tag = lambda name: None
_started = False


def start(on_announce, on_achieve, tag_lookup):
    global resolve_tag, _started
    game.on_announce = on_announce
    game.on_achieve = on_achieve
    resolve_tag = tag_lookup
    if not _started:
        _started = True
        threading.Thread(target=game.run, daemon=True, name="blob-arena").start()


async def handle_fastapi_ws(websocket, auth_user=None):
    """FastAPI WebSocket handler for Classic Blob Arena (/ws)."""
    await websocket.accept()
    loop = asyncio.get_running_loop()
    conn = ws.AsyncWsConn(websocket, loop)
    player = None
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(msg, dict):
                continue
            if player is None:
                if msg.get("t") != "join":
                    continue
                req_name = auth_user["tag"] if auth_user else msg.get("name")
                name = resolve_tag(req_name)
                if name is None:
                    ws.send(conn, {"t": "err", "error": "Sign in on the Hub first so your gamer tag is registered!"})
                    await asyncio.sleep(0.05)
                    break
                color = msg.get("color")
                if not isinstance(color, int) or not 0 <= color < len(COLORS):
                    color = auth_user["colorIdx"] if auth_user else random.randrange(len(COLORS))
                player = game.join(conn, name, color)
                if player is None:
                    ws.send(conn, {"t": "err", "error": "Arena is full"})
                    await asyncio.sleep(0.05)
                    break
                ws.send(conn, {"t": "hi", "you": player.id, "season": 1})
            else:
                game.command(player, msg)
    except Exception:
        pass
    finally:
        if player is not None:
            game.leave(player)
        conn.close()
