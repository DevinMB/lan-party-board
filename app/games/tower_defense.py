"""Tower Defense (Season 3: FIRE): a small co-op tower defense for the OMACON LAN board. Standard library only.

Everyone on the Wi-Fi defends the same path from their phone. The server runs the waves, towers
and gold at 10 Hz; phones send build/upgrade/sell taps over /ws/td and draw what comes back.
Each player has their own gold; lives are shared. Leaderboard points: 1 per 100 damage dealt.

Season 2 adds a map rotation (bigger maps, one with two entrances), Tesla and Sniper towers, armored
knights, healers, splitters and flyers, roguelike relics (every 2 waves each player picks 1 of 3 upgrades
for their own towers), and enemy mutations that stack every 5 waves (right after each boss wave).
Season 3 is FIRE: much bigger maps with 3-4 entry lanes (phones pan and zoom), the 🔥 Flamer tower (burns,
ignoring armor), the Phoenix (reborn once) and the 🔥 Napalm relic. td.html draws an animated fire background.
"""
import asyncio
import json
import math
import random
import threading
import time

from app import game_mutators, ws_bridge as ws
from app.games.blob_arena import COLORS  # same player colors as Blob Arena

TICK = 0.1
# Map rotation: a new map every game. Each path is a list of tile-centre waypoints from an entrance (off the edge) to the base.
# "gold" and "lives" override START_GOLD and LIVES (more lanes need more towers and more slack).
MAPS = {
    "inferno": {"name": "Inferno", "icon": "🌋", "cols": 19, "rows": 30, "gold": 520, "lives": 30, "paths": [
        [(2.5, -0.5), (2.5, 6.5), (7.5, 6.5), (7.5, 12.5), (9.5, 12.5), (9.5, 20.5), (9.5, 23.5), (14.5, 23.5), (14.5, 27.5), (9.5, 27.5), (9.5, 30.5)],
        [(16.5, -0.5), (16.5, 6.5), (11.5, 6.5), (11.5, 12.5), (9.5, 12.5), (9.5, 20.5), (9.5, 23.5), (14.5, 23.5), (14.5, 27.5), (9.5, 27.5), (9.5, 30.5)],
        [(-0.5, 15.5), (4.5, 15.5), (4.5, 20.5), (9.5, 20.5), (9.5, 23.5), (14.5, 23.5), (14.5, 27.5), (9.5, 27.5), (9.5, 30.5)],
        [(19.5, 15.5), (14.5, 15.5), (14.5, 20.5), (9.5, 20.5), (9.5, 23.5), (14.5, 23.5), (14.5, 27.5), (9.5, 27.5), (9.5, 30.5)]]},
    "caldera": {"name": "Caldera", "icon": "🏔️", "cols": 17, "rows": 26, "gold": 380, "lives": 25, "paths": [
        [(8.5, -0.5), (8.5, 4.5), (3.5, 4.5), (3.5, 9.5), (8.5, 9.5), (8.5, 14.5), (8.5, 18.5), (3.5, 18.5), (3.5, 22.5), (8.5, 22.5), (8.5, 26.5)],
        [(-0.5, 12.5), (4.5, 12.5), (4.5, 14.5), (8.5, 14.5), (8.5, 18.5), (3.5, 18.5), (3.5, 22.5), (8.5, 22.5), (8.5, 26.5)],
        [(17.5, 6.5), (13.5, 6.5), (13.5, 14.5), (8.5, 14.5), (8.5, 18.5), (3.5, 18.5), (3.5, 22.5), (8.5, 22.5), (8.5, 26.5)]]},
    "ashlands": {"name": "Ashlands", "icon": "🔥", "cols": 23, "rows": 23, "gold": 440, "lives": 25, "paths": [  # base in the middle
        [(4.5, -0.5), (4.5, 4.5), (11.5, 4.5), (11.5, 11.5)],
        [(23.5, 4.5), (18.5, 4.5), (18.5, 11.5), (11.5, 11.5)],
        [(18.5, 23.5), (18.5, 18.5), (11.5, 18.5), (11.5, 11.5)],
        [(-0.5, 18.5), (4.5, 18.5), (4.5, 11.5), (11.5, 11.5)]]},
}
LIVES = 20
START_GOLD = 200
FIRST_WAVE_SECS = 25       # big maps: time to build before wave 1
WAVE_GAP_SECS = 10
OVER_SECS = 15
SPAWN_GAP = 0.7
MAX_PLAYERS = 16
NAME_MAX = 20
MAX_LEVEL = 3              # 🔧 Master Builder raises it to 4 for that player
SELL_REFUND = 0.7
PTS_PER_DMG = 0.01         # leaderboard points: 1 per 100 damage dealt
CASH_MULT = 1.1            # all gold income (kills and wave bonuses) is multiplied by this
SAW_SPIN = 3.5             # 🪚 Buzzsaw blades orbit at this many radians per second (td.html spins them the same)
RELIC_EVERY = 2            # waves between relic picks
PICK_SECS = 20             # an unpicked relic offer picks itself
# sent to phones on join, so td.html never duplicates these
TOWERS = {
    "blaster": {"name": "Blaster", "icon": "🔫", "cost": 60, "range": 2.5, "dmg": 10, "rate": 2.0},
    "frost": {"name": "Frost", "icon": "❄️", "cost": 90, "range": 2.0, "dmg": 4, "rate": 1.5, "slow": 0.5, "slowSecs": 1.5},
    "cannon": {"name": "Cannon", "icon": "💣", "cost": 130, "range": 2.2, "dmg": 28, "rate": 0.7, "splash": 1.0},
    "tesla": {"name": "Tesla", "icon": "⚡", "cost": 160, "range": 2.4, "dmg": 18, "rate": 1.2, "chain": 3},
    "flamer": {"name": "Flamer", "icon": "🔥", "cost": 120, "range": 1.8, "dmg": 5, "rate": 3.0, "burn": 14, "burnSecs": 3},
    "saw": {"name": "Buzzsaw", "icon": "🪚", "cost": 150, "range": 1.3, "dmg": 13, "rate": 4.0, "blades": 2, "shred": 1},
    "laser": {"name": "Laser", "icon": "🔆", "cost": 220, "range": 3.6, "dmg": 60, "rate": 0.8},
    "sniper": {"name": "Sniper", "icon": "🎯", "cost": 180, "range": 6.0, "dmg": 90, "rate": 0.4, "pierce": True},
}
ENEMIES = {  # armor is taken off every hit (Snipers ignore it); fly = straight line from the entrance to the base
    "grunt": {"hp": 40, "speed": 1.1, "gold": 4, "leak": 1},
    "runner": {"hp": 22, "speed": 2.0, "gold": 3, "leak": 1},
    "tank": {"hp": 170, "speed": 0.6, "gold": 12, "leak": 2},
    "knight": {"hp": 110, "speed": 0.8, "gold": 10, "leak": 2, "armor": 3},
    "healer": {"hp": 90, "speed": 0.9, "gold": 10, "leak": 1},
    "splitter": {"hp": 100, "speed": 1.0, "gold": 6, "leak": 1},
    "flyer": {"hp": 50, "speed": 1.4, "gold": 6, "leak": 1, "fly": True},
    "phoenix": {"hp": 130, "speed": 1.0, "gold": 14, "leak": 2, "reborn": True},  # comes back once at half health
    "boss": {"hp": 1400, "speed": 0.45, "gold": 90, "leak": 10},
}
# Roguelike relics: key -> (icon, name, what it does, max stacks). Each player's relics only touch their own towers.
RELICS = {
    "overclock": ("🔫", "Overclock", "Your Blasters fire 30% faster", 3),
    "deepfreeze": ("❄️", "Deep Freeze", "Your Frost slows harder and longer", 2),
    "bigbang": ("💣", "Big Bang", "Your Cannon blasts are 40% bigger", 2),
    "coil": ("⚡", "Arc Coil", "Your Tesla chains to 2 more enemies", 2),
    "lens": ("🔆", "Focus Lens", "Your Lasers deal 30% more damage", 2),
    "napalm": ("🔥", "Napalm", "Your Flamers burn 50% hotter and longer", 2),
    "serrated": ("🪚", "Serrated Edge", "Your Buzzsaws get +1 blade and shred double armor", 2),
    "hollow": ("🎯", "Hollow Points", "Your Snipers crit 25% of the time for 3x", 2),
    "rapid": ("⏱️", "Hair Trigger", "All your towers fire 12% faster", 3),
    "barrels": ("🔭", "Long Barrels", "All your towers reach 0.4 tiles further", 2),
    "exec": ("☠️", "Executioner", "+60% damage to enemies under 30% health", 1),
    "interest": ("💰", "Interest", "Earn 10% of your gold after each wave (up to 60)", 2),
    "bargain": ("🏷️", "Bargain", "Towers and upgrades cost 15% less", 2),
    "bounty": ("🪙", "Bounty", "+30% gold from your kills", 2),
    "master": ("🔧", "Master Builder", "Your towers can reach level 4", 1),
    "medic": ("❤️", "Field Medic", "The whole team gets +4 lives", 3),
}
# Enemy mutations: one more stacks on waves 6, 11, 16… key -> (icon, name, what it does)
MUTATIONS = {
    "swift": ("🏃", "Swift", "Enemies move 12% faster"),
    "tough": ("🪨", "Tough", "Enemies have 12% more health"),
    "regen": ("💚", "Regenerating", "Enemies heal 1% of their health per second"),
    "armored": ("🛡️", "Armored", "Every enemy gets +2 armor"),
    "swarm": ("🐜", "Swarm", "Waves bring 30% more enemies"),
}


class Route:
    """One way through a map: waypoints plus the segments to walk them."""
    def __init__(self, pts):
        self.pts, self.segs, d = pts, [], 0.0
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            n = math.hypot(x1 - x0, y1 - y0)
            self.segs.append((d, n, x0, y0, x1, y1))
            d += n
        self.length = d

    def where(self, d):
        """Position after travelling d tiles."""
        for start, length, x0, y0, x1, y1 in self.segs:
            if d <= start + length:
                k = (d - start) / length
                return x0 + (x1 - x0) * k, y0 + (y1 - y0) * k
        return self.pts[-1]


class Map:
    def __init__(self, key):
        m = MAPS[key]
        self.key, self.name, self.icon, self.cols, self.rows = key, m["name"], m["icon"], m["cols"], m["rows"]
        self.paths = m["paths"]
        self.routes = [Route(p) for p in self.paths]
        self.fly = [Route([p[0], p[-1]]) for p in self.paths]  # flyers go straight from an entrance to the base
        self.tiles = set()
        for pts in self.paths:
            for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
                n = int(abs(x1 - x0) + abs(y1 - y0))
                for t in range(n + 1):
                    k = t / max(n, 1)
                    tx, ty = math.floor(x0 + (x1 - x0) * k), math.floor(y0 + (y1 - y0) * k)
                    if 0 <= tx < self.cols and 0 <= ty < self.rows:
                        self.tiles.add((tx, ty))

    def info(self):
        return {"key": self.key, "name": self.name, "icon": self.icon, "cols": self.cols, "rows": self.rows,
                "paths": self.paths, "tiles": sorted(self.tiles)}


def upgrade_cost(kind, level):
    return round(TOWERS[kind]["cost"] * 0.8 * level)


def wave_plan(w, swarm):
    plan = []
    for i in range(int((6 + 2 * w) * (1 + 0.3 * swarm))):
        kind = "grunt"
        if w >= 3 and i % 3 == 2:
            kind = "runner"
        if w >= 5 and i % 5 == 1:
            kind = "knight"
        if w >= 5 and i % 5 == 4:
            kind = "tank"
        if w >= 8 and i % 7 == 5:
            kind = "splitter"
        if w >= 9 and i % 9 == 6:
            kind = "healer"
        if w >= 7 and i % 8 == 4:
            kind = "phoenix"
        if w >= 11 and w % 2 == 1 and i % 5 == 3:
            kind = "flyer"
        plan.append(kind)
    if w % 10 == 0:
        plan.append("boss")
    return plan


class Player:
    def __init__(self, pid, name, color, conn):
        self.id, self.name, self.color, self.conn = pid, name, color, conn
        self.gold = START_GOLD
        self.pts = 0.0        # not yet banked to the board
        self.game_pts = 0.0   # this game, for the TV and HUD
        self.kills = 0
        self.relics = {}      # this game's relics: key -> stacks
        self.offer, self.offer_end = None, 0.0
        self.reported = set()

    def relic(self, k):
        return self.relics.get(k, 0)

    def cost(self, base):
        return round(base * 0.85 ** self.relic("bargain"))

    def max_level(self):
        return MAX_LEVEL + self.relic("master")


class Tower:
    __slots__ = ("kind", "x", "y", "level", "owner", "owner_name", "spent", "cd", "hits")

    def __init__(self, kind, x, y, owner, spent):
        self.kind, self.x, self.y, self.level = kind, x, y, 1
        self.owner, self.owner_name = owner, owner.name
        self.spent, self.cd = spent, 0.0
        self.hits = {}  # 🪚 Buzzsaw: enemy id -> when its blades may cut that enemy again


class Enemy:
    __slots__ = ("id", "kind", "hp", "maxhp", "d", "speed", "gold", "leak", "slow", "slow_until", "x", "y", "route", "armor",
                 "burn", "burn_until", "burner", "reborn")

    def __init__(self, eid, kind, scale, wave, route, muts, hp_mult=1.0, spd_mult=1.0, gold_mult=1.0):
        e = ENEMIES[kind]
        self.id, self.kind, self.route = eid, kind, route
        self.hp = self.maxhp = e["hp"] * scale * (1.12 ** muts.count("tough")) * hp_mult
        self.d, self.leak = 0.0, e["leak"]
        self.speed = e["speed"] * (1.12 ** muts.count("swift")) * spd_mult
        self.armor = e.get("armor", 0) + 2 * muts.count("armored")
        self.gold = max(1, round(e["gold"] * (1 + 0.04 * (wave - 1)) * CASH_MULT * gold_mult))
        self.slow, self.slow_until = 1.0, 0.0
        self.burn, self.burn_until, self.burner = 0.0, 0.0, None  # 🔥 damage per second, until when, which tower
        self.reborn = bool(e.get("reborn"))                         # a Phoenix still has its second life
        self.x, self.y = route.pts[0]


class Game:
    def __init__(self):
        self.lock = threading.Lock()
        self.players = {}
        self.phase = "idle"       # idle -> play -> over -> play ... (idle when nobody is connected)
        self.map = Map("inferno")
        self.next_map = self._pick_map()
        self.towers = {}          # (x, y) -> Tower
        self.enemies, self.queue, self.shots = [], [], []
        self.wave, self.lives = 0, LIVES
        self.muts = []            # enemy mutations so far this game (they stack)
        self.wave_lives = LIVES   # lives when the current wave started
        self.next_at = None       # when the next wave starts (None while a wave is running)
        self.ends_at = 0.0
        self.away = {}            # tag -> Player who left this game: keeps their gold and score, and their towers still earn for them
        self.results, self.last = [], None
        self._ids = 0
        self._spawned = 0         # enemies spawned this game (alternates entrances on two-path maps)
        self._heal_at = 0.0
        self._bank, self._feats = [], []
        self._force_slow = True
        self.on_bank = lambda headline, earned: None
        self.on_achieve = lambda name, key: None
        self.summary = self._summary()

    def _id(self):
        self._ids += 1
        return self._ids

    def start_gold(self):
        return MAPS[self.map.key].get("gold", START_GOLD)

    def _pick_map(self):
        return random.choice([k for k in MAPS if k != self.map.key])

    def _feat(self, p, key):
        if p and key not in p.reported:
            p.reported.add(key)
            self._feats.append((p, key))

    def _tell(self, p, text):
        ws.send(p.conn, {"t": "msg", "text": text})

    def _all(self, text):
        for p in self.players.values():
            ws.send(p.conn, {"t": "msg", "text": text, "good": True})

    def _owner(self, t):
        return t.owner or self.away.get(t.owner_name.casefold())  # towers keep earning while their owner is away

    # ---- players ----
    def join(self, conn, name, color):
        with self.lock:
            if len(self.players) >= MAX_PLAYERS:
                return None
            p = Player(self._id(), name, color, conn)
            now = time.time()
            if self.phase == "idle":
                self._new_game(now)
            old = self.away.pop(name.casefold(), None)
            if old:  # a phone that dropped (or backed out) and came back picks up where it left off
                p.gold, p.pts, p.game_pts, p.kills, p.relics = old.gold, old.pts, old.game_pts, old.kills, old.relics
            else:
                p.gold = self.start_gold() + 40 * self.wave
            for t in self.towers.values():  # reclaim towers left behind under the same tag
                if t.owner is None and t.owner_name.casefold() == name.casefold():
                    t.owner = p
            self.players[p.id] = p
            self._force_slow = True
            return p

    def leave(self, p):
        with self.lock:
            self.players.pop(p.id, None)
            self._bank_points([p], None)
            if self.phase != "idle":
                self.away[p.name.casefold()] = p
            for t in self.towers.values():
                if t.owner is p:
                    t.owner = None   # the tower keeps defending
            if not self.players:
                self.phase = "idle"
                self.towers, self.enemies, self.queue, self.away = {}, [], [], {}
            self._force_slow = True

    def command(self, p, msg):
        with self.lock:
            if self.phase != "play":
                return
            t, x, y = msg.get("t"), msg.get("x"), msg.get("y")
            if t == "next":
                if self.next_at is not None:
                    self.next_at = min(self.next_at, time.time())
                return
            if t == "relic":
                i = msg.get("i")
                if p.offer and isinstance(i, int) and 0 <= i < len(p.offer):
                    self._take(p, p.offer[i])
                return
            if not isinstance(x, int) or not isinstance(y, int) or not (0 <= x < self.map.cols and 0 <= y < self.map.rows):
                return
            tower = self.towers.get((x, y))
            if t == "build":
                kind = msg.get("kind")
                if kind not in TOWERS or tower or (x, y) in self.map.tiles:
                    return
                cost = p.cost(TOWERS[kind]["cost"])
                if p.gold < cost:
                    return self._tell(p, "Not enough gold")
                p.gold -= cost
                self.towers[(x, y)] = Tower(kind, x, y, p, cost)
            elif t == "up" and tower and tower.owner is p and tower.level < p.max_level():
                cost = p.cost(upgrade_cost(tower.kind, tower.level))
                if p.gold < cost:
                    return self._tell(p, "Not enough gold")
                p.gold -= cost
                tower.spent += cost
                tower.level += 1
                if tower.level >= MAX_LEVEL:
                    self._feat(p, "max")
            elif t == "sell" and tower and tower.owner is p:
                p.gold += round(tower.spent * SELL_REFUND)
                del self.towers[(x, y)]

    # ---- relics ----
    def _offer(self, p, now):
        avail = [k for k, v in RELICS.items() if p.relic(k) < v[3]]
        if avail:
            p.offer, p.offer_end = random.sample(avail, min(3, len(avail))), now + PICK_SECS

    def _take(self, p, k):
        p.relics[k] = p.relic(k) + 1
        p.offer = None
        if k == "medic":
            self.lives += 4
            self._all(f"❤️ {p.name} patched up the base: +4 lives")
        self._force_slow = True

    # ---- game flow ----
    def _new_game(self, now):
        self.phase = "play"
        self.map, self.next_map = Map(self.next_map), None
        self.next_map = self._pick_map()
        self.wave, self.lives, self.muts, self._spawned = 0, MAPS[self.map.key].get("lives", LIVES), [], 0
        self.towers, self.enemies, self.queue, self.away = {}, [], [], {}
        self.next_at = now + FIRST_WAVE_SECS
        for p in self.players.values():
            p.gold, p.pts, p.game_pts, p.kills = self.start_gold(), 0.0, 0.0, 0
            p.relics, p.offer = {}, None
        self._force_slow = True

    def _start_wave(self, now):
        self.wave += 1
        self.next_at = None
        self.wave_lives = self.lives  # a wave with no leaks pays a perfect bonus
        if self.wave % 5 == 1 and self.wave > 1:  # a new enemy mutation every 5 waves (6, 11, 16…: never on a boss wave)
            k = random.choice(list(MUTATIONS))
            self.muts.append(k)
            icon, name, desc = MUTATIONS[k]
            self._all(f"{icon} MUTATION: {name.upper()} · {desc}")
        scale = 1.2 ** (self.wave - 1) * (1 + 0.35 * (max(len(self.players), 1) - 1))
        plan = wave_plan(self.wave, self.muts.count("swarm"))
        self.queue = [(now + i * SPAWN_GAP + (2 if k == "boss" else 0), k, scale) for i, k in enumerate(plan)]
        self._force_slow = True

    def _wave_cleared(self, now):
        """End-of-wave cash for everyone: a base bonus, +50% if nothing leaked, plus 💰 Interest. Shown on every phone."""
        bonus = round((20 + 4 * self.wave) * CASH_MULT)
        perfect = self.lives >= self.wave_lives
        if perfect:
            bonus += bonus // 2
        for p in self.players.values():
            got = bonus
            interest = min(round((p.gold + bonus) * 0.1 * p.relic("interest")), 60 * p.relic("interest"))
            got += interest
            p.gold += got
            parts = [f"+{bonus}g" + (" (PERFECT +50%)" if perfect else "")] + ([f"💰 +{interest}g interest"] if interest else [])
            ws.send(p.conn, {"t": "cash", "gold": got, "text": f"🌊 WAVE {self.wave} CLEARED · " + " · ".join(parts)})
            if self.wave >= 10:
                self._feat(p, "w10")
            if self.wave >= 20:
                self._feat(p, "w20")
            if self.wave % RELIC_EVERY == 0 and not p.offer:
                self._offer(p, now)
        self._bank_points(list(self.players.values()) + list(self.away.values()), None)
        self.next_at = now + WAVE_GAP_SECS
        self._force_slow = True

    def _game_over(self, now):
        ranked = sorted(list(self.players.values()) + list(self.away.values()), key=lambda p: -p.game_pts)
        self.results = [[p.name, COLORS[p.color], round(p.game_pts)] for p in ranked[:5]]
        top = self.results[0] if self.results else None
        self.last = {"wave": self.wave, "top": top, "map": self.map.name}
        headline = f"🗼 Tower Defense: the base fell on wave {self.wave} ({self.map.icon} {self.map.name})"
        if top:
            headline += f"  ·  top defender {top[0]} ({top[2]:,})"
        self._bank_points(ranked, headline)
        self.phase, self.ends_at = "over", now + OVER_SECS
        self.enemies, self.queue = [], []
        for p in self.players.values():
            p.offer = None
        self._force_slow = True

    def _bank_points(self, players, headline):
        earned = []
        for p in players:
            whole = int(p.pts)
            if whole:
                p.pts -= whole
                earned.append([p.name, whole])
        if earned or headline:
            self._bank.append((headline, earned))

    def _spawn(self, kind, scale):
        lane = self._spawned % len(self.map.routes)  # enemies take turns between the entrances
        route = (self.map.fly if ENEMIES[kind].get("fly") else self.map.routes)[lane]
        self._spawned += 1
        eff = game_mutators.get_effective_fast("td")
        e = Enemy(
            self._id(), kind, scale, self.wave, route, self.muts,
            hp_mult=float(eff.get("enemyHpMult", 1.0)),
            spd_mult=float(eff.get("enemySpeedMult", 1.0)),
            gold_mult=float(eff.get("waveGoldMult", 1.0)),
        )
        self.enemies.append(e)
        return e

    def _hit(self, e, dmg, t, owner, pierce=False):
        if e.hp <= 0:
            return
        if owner and owner.relic("exec") and e.hp < e.maxhp * 0.3:
            dmg *= 1.6
        if not pierce and e.armor:
            dmg = max(dmg * 0.5, dmg - e.armor)
        real = min(dmg, e.hp)
        e.hp -= dmg
        if owner:
            owner.pts += real * PTS_PER_DMG
            owner.game_pts += real * PTS_PER_DMG
        if e.hp <= 0 and e.reborn:  # Phoenix: rises again once, at half health
            e.reborn, e.hp, e.burn = False, e.maxhp * 0.5, 0.0
            self.shots.append([e.x - 0.5, e.y - 0.5, round(e.x, 2), round(e.y, 2), "reborn"])
            return
        if e.hp <= 0:
            if owner:
                owner.gold += round(e.gold * (1 + 0.3 * owner.relic("bounty")))
                owner.kills += 1
                if e.kind == "boss":
                    self._feat(owner, "boss")
                if owner.kills >= 100:
                    self._feat(owner, "kill100")
            if e.kind == "splitter":  # pops into two runners
                for k in range(2):
                    r = self._spawn("runner", e.maxhp / ENEMIES["splitter"]["hp"] * 0.8)
                    r.route, r.d = e.route, max(0.0, e.d - 0.3 * k)
                    r.x, r.y = e.route.where(r.d)

    def _saw(self, t, now, owner, rel):
        """🪚 Buzzsaw: blades orbit the tower and cut everything they pass through. Each cut strips armor for good."""
        spec = TOWERS["saw"]
        eff = game_mutators.get_effective_fast("td")
        n = spec["blades"] + t.level - 1 + rel("serrated")
        orbit = (spec["range"] + 0.3 * (t.level - 1) + 0.4 * rel("barrels")) * float(eff.get("towerRangeMult", 1.0))
        dmg = spec["dmg"] * (1.6 ** (t.level - 1)) * float(eff.get("towerDmgMult", 1.0))
        gap = 1 / (spec["rate"] * 1.12 ** rel("rapid"))  # seconds before the same enemy can be cut again
        cx, cy = t.x + 0.5, t.y + 0.5
        near = [e for e in self.enemies if e.hp > 0 and (e.x - cx) ** 2 + (e.y - cy) ** 2 <= (orbit + 0.5) ** 2]
        if not near:
            return
        if len(t.hits) > 64:
            t.hits = {k: v for k, v in t.hits.items() if v > now}
        for k in range(n):
            a = now * SAW_SPIN + k * 2 * math.pi / n
            bx, by = cx + math.cos(a) * orbit, cy + math.sin(a) * orbit
            for e in near:
                if e.hp > 0 and (e.x - bx) ** 2 + (e.y - by) ** 2 <= 0.16 and t.hits.get(e.id, 0) <= now:
                    t.hits[e.id] = now + gap
                    e.armor = max(0, e.armor - spec["shred"] * (2 if rel("serrated") else 1))
                    self._hit(e, dmg, t, owner, pierce=True)
                    self.shots.append([bx - 0.5, by - 0.5, round(e.x, 2), round(e.y, 2), "saw"])

    def _fire(self, t, now, dt):
        """One tower's turn: count down, find a target, shoot. Relics come from the owner."""
        owner = self._owner(t)
        rel = owner.relic if owner else (lambda k: 0)
        if t.kind == "saw":
            return self._saw(t, now, owner, rel)
        spec = TOWERS[t.kind]
        rate = spec["rate"] * 1.12 ** rel("rapid") * (1.3 ** rel("overclock") if t.kind == "blaster" else 1)
        t.cd -= dt * rate
        if t.cd > 0:
            return
        eff = game_mutators.get_effective_fast("td")
        dmg = spec["dmg"] * (1.6 ** (t.level - 1)) * (1.3 ** rel("lens") if t.kind == "laser" else 1) * float(eff.get("towerDmgMult", 1.0))
        rng = (spec["range"] + 0.3 * (t.level - 1) + 0.4 * rel("barrels")) * float(eff.get("towerRangeMult", 1.0))
        cx, cy = t.x + 0.5, t.y + 0.5
        target = None
        for e in self.enemies:  # Snipers pick the toughest in range; everything else, whoever is furthest along
            if e.hp > 0 and (e.x - cx) ** 2 + (e.y - cy) ** 2 <= rng * rng:
                if target is None or (e.hp > target.hp if t.kind == "sniper" else e.d > target.d):
                    target = e
        if target is None:
            return
        t.cd = 1.0
        self.shots.append([t.x, t.y, round(target.x, 2), round(target.y, 2), t.kind])
        if "splash" in spec:
            r = spec["splash"] * 1.4 ** rel("bigbang")
            for e in [e for e in self.enemies if (e.x - target.x) ** 2 + (e.y - target.y) ** 2 <= r * r]:
                self._hit(e, dmg, t, owner)
        elif "chain" in spec:
            hit, cur = [target], target
            for _ in range(spec["chain"] + 2 * rel("coil") - 1):
                nxt = min((e for e in self.enemies if e.hp > 0 and e not in hit
                           and (e.x - cur.x) ** 2 + (e.y - cur.y) ** 2 <= 2.25), default=None,
                          key=lambda e: (e.x - cur.x) ** 2 + (e.y - cur.y) ** 2)
                if nxt is None:
                    break
                self.shots.append([cur.x - 0.5, cur.y - 0.5, round(nxt.x, 2), round(nxt.y, 2), t.kind])
                hit.append(nxt)
                cur = nxt
            for k, e in enumerate(hit):
                self._hit(e, dmg * 0.7 ** k, t, owner)
        else:
            if t.kind == "sniper" and rel("hollow") and random.random() < 0.25 * rel("hollow"):
                dmg *= 3
            self._hit(target, dmg, t, owner, pierce=spec.get("pierce", False))
            if "burn" in spec:
                hot = 1.5 ** rel("napalm")
                dps = spec["burn"] * 1.6 ** (t.level - 1) * hot
                if dps >= target.burn or now >= target.burn_until:
                    target.burn, target.burner = dps, t
                target.burn_until = now + spec["burnSecs"] * hot
            if "slow" in spec:
                df = rel("deepfreeze")
                target.slow = spec["slow"] * 0.8 ** df
                target.slow_until = now + spec["slowSecs"] * (1 + 0.5 * df)

    def step(self, dt, now):
        self.shots = []
        if self.phase == "idle":
            return
        if self.phase == "over":
            if now >= self.ends_at:
                self._new_game(now)
            return
        for p in list(self.players.values()) + list(self.away.values()):
            if p.offer and now >= p.offer_end:
                self._take(p, random.choice(p.offer))
        if self.next_at is not None and now >= self.next_at:
            self._start_wave(now)
        while self.queue and self.queue[0][0] <= now:
            _, kind, scale = self.queue.pop(0)
            self._spawn(kind, scale)

        regen = 0.01 * self.muts.count("regen")
        heal = now >= self._heal_at
        if heal:
            self._heal_at = now + 1
        alive = []
        for e in self.enemies:
            if now >= e.slow_until:
                e.slow = 1.0
            e.d += e.speed * e.slow * dt
            if e.d >= e.route.length:
                self.lives -= e.leak
                self._force_slow = True
                continue
            e.x, e.y = e.route.where(e.d)
            if regen:
                e.hp = min(e.maxhp, e.hp + e.maxhp * regen * dt)
            alive.append(e)
        self.enemies = alive
        for e in [e for e in self.enemies if e.burn]:  # 🔥 burns ignore armor and credit the Flamer's owner
            if now >= e.burn_until:
                e.burn = 0.0
            elif e.hp > 0:
                t = e.burner
                self._hit(e, e.burn * dt, t, self._owner(t) if t else None, pierce=True)
        if heal:  # healers patch up everyone near them once a second
            for h in [e for e in self.enemies if e.kind == "healer"]:
                for e in self.enemies:
                    if e is not h and (e.x - h.x) ** 2 + (e.y - h.y) ** 2 <= 2.25:
                        e.hp = min(e.maxhp, e.hp + e.maxhp * 0.05)
        if self.lives <= 0:
            self.lives = 0
            return self._game_over(now)

        for t in list(self.towers.values()):
            self._fire(t, now, dt)
        self.enemies = [e for e in self.enemies if e.hp > 0]

        if self.next_at is None and not self.queue and not self.enemies:
            self._wave_cleared(now)

    # ---- what phones and the TV see ----
    def _summary(self):
        ranked = sorted(self.players.values(), key=lambda p: -p.game_pts)
        mine = {}
        for t in self.towers.values():
            if t.owner:
                mine[t.owner.id] = mine.get(t.owner.id, 0) + 1
        return {"phase": self.phase, "wave": self.wave, "lives": self.lives, "nextAt": self.next_at,
                "endsAt": self.ends_at, "results": self.results, "last": self.last, "season": 3,
                "map": f"{self.map.icon} {self.map.name}", "muts": "".join(MUTATIONS[k][0] for k in self.muts),
                "players": [[p.name, COLORS[p.color], round(p.game_pts), mine.get(p.id, 0)] for p in ranked]}

    def _broadcast(self, now, slow):
        if not self.players:
            return
        shared = {"t": "s", "ph": self.phase, "wave": self.wave, "lives": self.lives,
                  "next": None if self.next_at is None else max(0, round(self.next_at - now, 1)),
                  "end": max(0, round(self.ends_at - now, 1)) if self.phase == "over" else None,
                  "e": [[e.id, e.kind, round(e.x, 2), round(e.y, 2), round(e.hp / e.maxhp, 2), int(e.slow < 1), int(e.burn > 0)]
                        for e in self.enemies],
                  "tw": [[t.x, t.y, t.kind, t.level, t.owner.id if t.owner else 0, t.owner_name] for t in self.towers.values()],
                  "sh": self.shots}
        if slow:
            shared["pl"] = {p.id: [p.name, p.color] for p in self.players.values()}
            shared["res"] = self.results
            shared["map"] = self.map.info()
            shared["muts"] = self.muts
            shared["nextMap"] = [MAPS[self.next_map]["icon"], MAPS[self.next_map]["name"]]
            shared["nr"] = game_mutators.get_game_state_fast("td")
        for p in self.players.values():
            msg = {**shared, "gold": p.gold, "pts": round(p.game_pts)}
            if slow:
                msg.update(relics=p.relics, offer=p.offer, oend=round(p.offer_end - now, 1) if p.offer else 0,
                           disc=0.85 ** p.relic("bargain"), maxlv=p.max_level())
            ws.send(p.conn, msg)

    def run(self):
        last, slow_at = time.time(), 0.0
        while True:
            now = time.time()
            dt = min(now - last, 0.3)
            last = now
            with self.lock:
                self.step(dt, now)
                slow = self._force_slow or now >= slow_at
                if slow:
                    self._force_slow = False
                    slow_at = now + 1
                    self.summary = self._summary()  # read lock-free by /api/state
                self._broadcast(now, slow)
                bank, self._bank = self._bank, []
                feats, self._feats = self._feats, []
            for headline, earned in bank:  # outside our lock: these take the board's lock
                try:
                    self.on_bank(headline, earned)
                except Exception as e:
                    print("td bank failed:", e, flush=True)
            for p, key in feats:
                try:
                    label = self.on_achieve(p.name, key)
                except Exception as e:
                    print("td achievement failed:", e, flush=True)
                    continue
                if label:
                    ws.send(p.conn, {"t": "ach", "label": label})
            time.sleep(max(0.0, TICK - (time.time() - now)))


game = Game()
resolve_tag = lambda name: None  # set by start(): only gamer tags on the board may join


_started = False


def start(on_bank, on_achieve, tag_lookup):
    global resolve_tag, _started
    game.on_bank, game.on_achieve = on_bank, on_achieve
    resolve_tag = tag_lookup
    if not _started:
        _started = True
        threading.Thread(target=game.run, daemon=True, name="tower-defense").start()


async def handle_fastapi_ws(websocket, auth_user=None):
    """FastAPI WebSocket handler for Tower Defense (/ws/td)."""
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
                    ws.send(conn, {"t": "err", "error": "The game is full"})
                    await asyncio.sleep(0.05)
                    break
                ws.send(conn, {
                    "t": "hi", "you": player.id, "map": game.map.info(), "towers": TOWERS,
                    "maxLevel": MAX_LEVEL, "refund": SELL_REFUND, "relics": RELICS, "mutations": MUTATIONS,
                })
            else:
                game.command(player, msg)
    except Exception:
        pass
    finally:
        if player is not None:
            game.leave(player)
        conn.close()
