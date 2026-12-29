"""Main FastAPI application for OMACON LAN Hub & Wallboard v2."""
import asyncio
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import auth, bend_judge, board, checkpoints, economy, game_mutators, laws, llm_wallboard
from app.config import FRONTEND_DIR, settings
from app.db import db_session, import_legacy_state_if_needed, init_db
from app.games import blob_arena, farming, gate_siege, pet_battle, tower_defense, vampire_wars
from app.ws_bridge import board_hub


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    laws.seed_default_laws()
    if settings.legacy_state_path:
        import_legacy_state_if_needed(settings.legacy_state_path)
    checkpoints.ensure_boot_baseline()
    board_hub.bind_loop(asyncio.get_running_loop())

    blob_arena.start(
        board.on_arena_result,
        board.make_feat_granter("arena_", board.ARENA_ACHIEVEMENTS),
        board.resolve_tag_in_db,
    )
    tower_defense.start(
        board.on_td_result,
        board.make_feat_granter("td_", board.TD_ACHIEVEMENTS),
        board.resolve_tag_in_db,
    )

    board.register_summary_provider("arena", lambda: blob_arena.game.summary)
    board.register_summary_provider("td", lambda: tower_defense.game.summary)
    board.register_summary_provider("farm", farming.summary)
    board.register_summary_provider("vampire", vampire_wars.summary)
    board.register_summary_provider("pets", pet_battle.summary)
    board.register_summary_provider("siege", gate_siege.summary)
    board.register_summary_provider("laws", laws.summary)
    board.register_summary_provider("mutation", llm_wallboard.get_active_mutation)
    board.register_summary_provider("gameMutators", game_mutators.get_all_game_states)
    yield


app = FastAPI(title="OMACON LAN Gaming Hub & Wallboard", version="2.0.0", lifespan=lifespan)

# Mount static assets (local fonts, qrcode.min.js, shared.css, shared.js)
app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIR / "assets")), name="assets")


@app.exception_handler(board.BoardError)
async def _board_err(_req: Request, exc: board.BoardError):
    return JSONResponse(status_code=getattr(exc, "status_code", 400), content={"error": str(exc)})


# ---- Health ----

@app.get("/api/health")
def health():
    return {"ok": True, "version": "2.0.0", "llmProvider": settings.llm_provider}


# ---- Auth & Unique User Sessions ----

class RegisterReq(BaseModel):
    tag: str
    pin: str
    emoji: str = ""
    colorIdx: int | None = None
    adminPin: str = ""
    iconPassword: str = ""


class LoginReq(BaseModel):
    tag: str
    pin: str


class ProfileReq(BaseModel):
    emoji: str | None = None
    colorIdx: int | None = None
    iconPassword: str = ""


class RoleReq(BaseModel):
    userId: str
    role: str
    adminPin: str = ""


@app.get("/api/auth/me")
def api_me(user: dict[str, Any] | None = Depends(auth.current_user_optional)):
    return {
        "user": user,
        "isHostAdmin": auth.is_host_admin(user),
        "colors": auth.COLORS,
        "emojis": auth.PLAYER_EMOJIS,
        "restrictedEmojis": auth.RESTRICTED_EMOJIS,
    }


@app.post("/api/auth/register")
def api_register(req: RegisterReq, request: Request, response: Response):
    user, token = auth.register_user(
        tag=req.tag,
        pin=req.pin,
        emoji=req.emoji,
        color_idx=req.colorIdx,
        admin_pin=req.adminPin,
        icon_password=req.iconPassword,
        device_label=auth.device_label_from_request(request),
    )
    auth.set_session_cookie(response, token)
    board.push_event(f"{user['emoji']} {user['tag']} joined the LAN Hub!", category="board")
    return {"user": user}


@app.post("/api/auth/login")
def api_login(req: LoginReq, request: Request, response: Response):
    user, token = auth.login_user(
        tag=req.tag,
        pin=req.pin,
        device_label=auth.device_label_from_request(request),
    )
    auth.set_session_cookie(response, token)
    return {"user": user}


@app.post("/api/auth/logout")
def api_logout(request: Request, response: Response):
    auth.logout_token(request.cookies.get(auth.SESSION_COOKIE))
    auth.clear_session_cookie(response)
    return {"ok": True}


@app.post("/api/auth/profile")
def api_profile(req: ProfileReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    updated = auth.update_profile(
        user["id"],
        emoji=req.emoji,
        color_idx=req.colorIdx,
        icon_password=req.iconPassword,
    )
    board_hub.notify_sync("state")
    return {"user": updated}


@app.post("/api/auth/role")
def api_role(req: RoleReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    is_admin = auth.is_host_admin(user) or (req.adminPin and req.adminPin == settings.admin_pin)
    if not is_admin:
        raise HTTPException(403, "Host admin permission or ADMIN_PIN required")
    updated = auth.elevate_role(req.userId, req.role)
    board.push_event(f"⚖️ {updated['tag']} is now {updated['role'].upper()}!", category="law")
    return {"user": updated}


@app.get("/api/auth/sessions")
def api_sessions(user: dict[str, Any] = Depends(auth.current_user_required)):
    return {"sessions": auth.list_sessions_for_user(user["id"])}


# ---- Economy ----

@app.get("/api/economy/rules")
def api_economy_rules():
    return {"costs": economy.POINT_COSTS, "earning": economy.EARNING_RULES}


@app.get("/api/economy/ledger")
def api_my_ledger(user: dict[str, Any] = Depends(auth.current_user_required)):
    return {"balance": user["points"], "ledger": economy.get_ledger(user["id"])}


@app.get("/api/economy/global")
def api_global_ledger():
    return {"ledger": economy.get_recent_global_ledger()}


# ---- Wallboard Core ----

@app.get("/api/state")
def api_state():
    return board.snapshot()


@app.post("/api/action")
def api_action(action: dict[str, Any], user: dict[str, Any] = Depends(auth.current_user_required)):
    return board.do_board_action(action, user)


@app.websocket("/ws/board")
async def ws_board(websocket: WebSocket):
    await board_hub.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        board_hub.disconnect(websocket)
    except Exception:
        board_hub.disconnect(websocket)


# ---- Laws of the Wallboard ----

class LawReq(BaseModel):
    title: str
    body: str


class LawVoteReq(BaseModel):
    lawId: str
    support: bool = True


class LawIdReq(BaseModel):
    lawId: str


@app.get("/api/laws")
def api_laws():
    return laws.list_laws()


@app.post("/api/laws/decree")
def api_decree_law(req: LawReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return {"law": laws.decree_law(user, req.title, req.body), **laws.list_laws()}


@app.post("/api/laws/propose")
def api_propose_law(req: LawReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return {"law": laws.propose_law(user, req.title, req.body), **laws.list_laws()}


@app.post("/api/laws/vote")
def api_vote_law(req: LawVoteReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return {"law": laws.vote_law(user, req.lawId, req.support), **laws.list_laws()}


@app.post("/api/laws/repeal")
def api_repeal_law(req: LawIdReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    laws.repeal_law(user, req.lawId)
    return laws.list_laws()


@app.get("/api/laws/bend")
def api_bend_info():
    return bend_judge.get_bend_info()


@app.post("/api/laws/clauses")
def api_bend_clauses(updates: dict[str, bool], user: dict[str, Any] = Depends(auth.current_user_required)):
    raise HTTPException(
        403,
        "Bend Constitutional Laws (laws/wallboard_laws.bend) are immutable and cannot be modified at runtime.",
    )


# ---- LLM Wallboard Vibe Studio & Point Shop ----

class PromptReq(BaseModel):
    prompt: str
    tier: str = "standard"


class ShopReq(BaseModel):
    item: str
    text: str = ""
    preset: str = ""


class OracleConfigReq(BaseModel):
    provider: str = "ollama"
    ollamaHost: str = ""
    model: str = ""


class OracleTestReq(BaseModel):
    ollamaHost: str = ""


class GamePromptReq(BaseModel):
    game: str
    prompt: str


class GamePurgeReq(BaseModel):
    layerId: str


@app.get("/api/studio/state")
def api_studio_state():
    cfg = llm_wallboard.get_oracle_config()
    return {
        "active": llm_wallboard.get_active_mutation(),
        "history": llm_wallboard.list_mutation_history(),
        "presets": llm_wallboard.PRESET_VIBES,
        "costs": economy.POINT_COSTS,
        "provider": cfg["provider"],
        "model": cfg["model"] or ("auto (first available)" if cfg["provider"] == "ollama" else "oracle-v2"),
        "oracleConfig": cfg,
        "laws": laws.list_laws(),
        "bend": bend_judge.get_bend_info(),
        "gameMutators": game_mutators.get_all_game_states(),
        "gameHistory": game_mutators.list_game_history(),
        "gamesMeta": game_mutators.GAMES_META,
    }


@app.get("/api/studio/game-mutators")
def api_game_mutators_state():
    return {
        "games": game_mutators.get_all_game_states(),
        "history": game_mutators.list_game_history(),
        "costs": economy.POINT_COSTS,
        "bend": bend_judge.get_game_bend_info(),
    }


@app.post("/api/studio/game-mutators/prompt")
async def api_game_mutator_prompt(req: GamePromptReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    res = await game_mutators.submit_game_prompt(user, req.game, req.prompt)
    return {**res, "balance": economy.get_balance(user["id"])}


@app.post("/api/studio/game-mutators/{game}/purge")
def api_game_mutator_purge(game: str, req: GamePurgeReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    res = game_mutators.purge_game_layer(user, game, req.layerId)
    return {**res, "balance": economy.get_balance(user["id"])}


@app.post("/api/studio/game-mutators/{game}/reset")
def api_game_mutator_reset(game: str, user: dict[str, Any] = Depends(auth.current_user_required)):
    res = game_mutators.reset_game_stack(user, game)
    return {**res, "balance": economy.get_balance(user["id"])}


@app.post("/api/studio/oracle/test")
async def api_studio_oracle_test(req: OracleTestReq, user: dict[str, Any] = Depends(auth.require_admin)):
    return await llm_wallboard.discover_ollama_models(req.ollamaHost)


@app.post("/api/studio/oracle/config")
def api_studio_oracle_config(req: OracleConfigReq, user: dict[str, Any] = Depends(auth.require_admin)):
    cfg = llm_wallboard.set_oracle_config(user, req.provider, req.ollamaHost, req.model)
    return {"ok": True, "oracleConfig": cfg}


@app.post("/api/studio/prompt")
async def api_studio_prompt(req: PromptReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    res = await llm_wallboard.submit_llm_prompt(user, req.prompt, tier=req.tier)
    return {**res, "balance": economy.get_balance(user["id"])}


@app.post("/api/studio/shop")
def api_studio_shop(req: ShopReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    res = llm_wallboard.trigger_shop_item(user, req.item, text=req.text, preset=req.preset)
    return {**res, "balance": economy.get_balance(user["id"])}


@app.post("/api/studio/revert")
def api_studio_revert(user: dict[str, Any] = Depends(auth.current_user_required)):
    return llm_wallboard.revert_active_mutation(user)


# ---- Real-time WebSockets: Blob Royale & Tower Defense ----

@app.websocket("/ws")
async def ws_blob(websocket: WebSocket):
    u = auth.get_user_by_token(websocket.cookies.get(auth.SESSION_COOKIE))
    await blob_arena.handle_fastapi_ws(websocket, auth_user=u)


@app.websocket("/ws/td")
async def ws_td(websocket: WebSocket):
    u = auth.get_user_by_token(websocket.cookies.get(auth.SESSION_COOKIE))
    await tower_defense.handle_fastapi_ws(websocket, auth_user=u)


# ---- Game 1: Night Farm (Persistent Overnight Farming Sim) ----

class PlantReq(BaseModel):
    plots: list[int]
    crop: str


class PlotListReq(BaseModel):
    plots: list[int] | None = None
    sell: bool = True


class OrderReq(BaseModel):
    orderId: str


class UpgradeReq(BaseModel):
    upgrade: str


class TargetUserReq(BaseModel):
    targetId: str


@app.get("/api/farm/state")
def api_farm_state(user: dict[str, Any] = Depends(auth.current_user_required)):
    return farming.get_farm_state(user)


@app.post("/api/farm/plant")
def api_farm_plant(req: PlantReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return farming.plant_crop(user, req.plots, req.crop)


@app.post("/api/farm/water")
def api_farm_water(req: PlotListReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return farming.water_plots(user, req.plots)


@app.post("/api/farm/harvest")
def api_farm_harvest(req: PlotListReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return farming.harvest_plots(user, req.plots, sell_immediately=req.sell)


@app.post("/api/farm/order")
def api_farm_order(req: OrderReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return farming.fulfill_order(user, req.orderId)


@app.post("/api/farm/upgrade")
def api_farm_upgrade(req: UpgradeReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return farming.buy_upgrade(user, req.upgrade)


@app.post("/api/farm/water-neighbor")
def api_farm_neighbor(req: TargetUserReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return farming.water_neighbor(user, req.targetId)


# ---- Game 2: Vampire Wars (Mafia Wars RPG) ----

class KeyReq(BaseModel):
    key: str
    qty: int = 1


class VaultReq(BaseModel):
    action: str
    amount: int = Field(..., gt=0)


class StatReq(BaseModel):
    stat: str


class BountyReq(BaseModel):
    targetId: str
    amount: int = Field(..., ge=200)


@app.get("/api/vampire/state")
def api_vamp_state(user: dict[str, Any] = Depends(auth.current_user_required)):
    return vampire_wars.get_vampire_state(user)


@app.post("/api/vampire/mission")
def api_vamp_mission(req: KeyReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return vampire_wars.do_mission(user, req.key)


@app.post("/api/vampire/collect")
def api_vamp_collect(user: dict[str, Any] = Depends(auth.current_user_required)):
    return vampire_wars.collect_income(user)


@app.post("/api/vampire/vault")
def api_vamp_vault(req: VaultReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return vampire_wars.vault_action(user, req.action, req.amount)


@app.post("/api/vampire/minion")
def api_vamp_minion(req: KeyReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return vampire_wars.buy_minion(user, req.key, req.qty)


@app.post("/api/vampire/ability")
def api_vamp_ability(req: KeyReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return vampire_wars.buy_ability(user, req.key)


@app.post("/api/vampire/skill")
def api_vamp_skill(req: StatReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return vampire_wars.spend_skill_point(user, req.stat)


@app.post("/api/vampire/heal")
def api_vamp_heal(user: dict[str, Any] = Depends(auth.current_user_required)):
    return vampire_wars.heal_vampire(user)


@app.post("/api/vampire/coven")
def api_vamp_coven(req: TargetUserReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return vampire_wars.recruit_coven(user, req.targetId)


@app.post("/api/vampire/bounty")
def api_vamp_bounty(req: BountyReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return vampire_wars.place_bounty(user, req.targetId, req.amount)


@app.post("/api/vampire/fight")
def api_vamp_fight(req: TargetUserReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return vampire_wars.fight(user, req.targetId)


# ---- Game 5: Tamagotchi Pet Battle ----

class AdoptReq(BaseModel):
    name: str
    species: str


class CareReq(BaseModel):
    action: str


class HatReq(BaseModel):
    hat: str


class BattleReq(BaseModel):
    opponentId: str


@app.get("/api/pets/state")
def api_pets_state(user: dict[str, Any] = Depends(auth.current_user_required)):
    return pet_battle.get_pet_state(user)


@app.post("/api/pets/adopt")
def api_pets_adopt(req: AdoptReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return pet_battle.adopt_pet(user, req.name, req.species)


@app.post("/api/pets/care")
def api_pets_care(req: CareReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return pet_battle.care_action(user, req.action)


@app.post("/api/pets/hat")
def api_pets_hat(req: HatReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return pet_battle.buy_or_equip_hat(user, req.hat)


@app.post("/api/pets/battle")
def api_pets_battle(req: BattleReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return pet_battle.battle(user, req.opponentId)


# ---- Game 6: Gate Siege (The Fake Mobile Ad, Made Real) ----

class SiegeUpgradeReq(BaseModel):
    key: str


class SiegeHeroReq(BaseModel):
    hero: str


class SiegeStartReq(BaseModel):
    stage: int = Field(1, ge=1, le=999)


class SiegeFinishReq(BaseModel):
    runId: str
    stage: int = Field(1, ge=1, le=999)
    victory: bool = False
    score: int = Field(0, ge=0)
    peakArmy: int = Field(1, ge=1)
    kills: int = Field(0, ge=0)
    gatesFlipped: int = Field(0, ge=0)
    bossKilled: bool = False
    durationSecs: float = Field(0.0, ge=0.0)
    grazes: int = Field(0, ge=0)
    goblinsSlain: int = Field(0, ge=0)
    bossHpPctLeft: int = Field(0, ge=0, le=100)
    noHitBoss: bool = False
    maxCombo: int = Field(0, ge=0)
    relicName: str = ""


@app.get("/api/siege/state")
def api_siege_state(user: dict[str, Any] = Depends(auth.current_user_required)):
    return gate_siege.get_siege_state(user)


@app.post("/api/siege/upgrade")
def api_siege_upgrade(req: SiegeUpgradeReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return gate_siege.buy_upgrade(user, req.key)


@app.post("/api/siege/hero")
def api_siege_hero(req: SiegeHeroReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return gate_siege.buy_or_equip_hero(user, req.hero)


@app.post("/api/siege/start")
def api_siege_start(req: SiegeStartReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return gate_siege.start_run(user, req.stage)


@app.post("/api/siege/finish")
def api_siege_finish(req: SiegeFinishReq, user: dict[str, Any] = Depends(auth.current_user_required)):
    return gate_siege.finish_run(
        user,
        run_id=req.runId,
        stage=req.stage,
        victory=req.victory,
        score=req.score,
        peak_army=req.peakArmy,
        kills=req.kills,
        gates_flipped=req.gatesFlipped,
        boss_killed=req.bossKilled,
        duration_secs=req.durationSecs,
        grazes=req.grazes,
        goblins_slain=req.goblinsSlain,
        boss_hp_pct_left=req.bossHpPctLeft,
        no_hit_boss=req.noHitBoss,
        max_combo=req.maxCombo,
        relic_name=req.relicName,
    )


# ---- Host-Only Moderation & Checkpoints (/api/admin/*) ----

class CheckpointCreateReq(BaseModel):
    label: str = Field(..., min_length=1, max_length=80)
    pinned: bool = False


class CheckpointRestoreReq(BaseModel):
    mode: str = "safe"


class CheckpointPinReq(BaseModel):
    pinned: bool


class FreezeReq(BaseModel):
    frozen: bool


class MuteReq(BaseModel):
    userId: str
    muted: bool


class AdminPointsReq(BaseModel):
    userId: str
    delta: int
    reason: str = "Host adjustment"


class KickReq(BaseModel):
    userId: str


@app.get("/api/admin/overview")
def api_admin_overview(admin: dict[str, Any] = Depends(auth.require_admin)):
    mod_state = llm_wallboard.get_moderation_state()
    muted_set = set(mod_state["mutedUserIds"])
    with db_session() as conn:
        user_rows = conn.execute("SELECT * FROM users ORDER BY points DESC, created_at ASC").fetchall()
        sess_rows = conn.execute(
            "SELECT user_id, COUNT(*) AS cnt FROM sessions GROUP BY user_id"
        ).fetchall()
        sess_map = {r["user_id"]: int(r["cnt"]) for r in sess_rows}
        players = []
        for r in user_rows:
            u = auth.user_public(r)
            cap = economy.get_hourly_cap_status(u["id"], conn=conn)
            u["hourlyCap"] = cap
            u["muted"] = u["id"] in muted_set
            u["sessionCount"] = sess_map.get(u["id"], 0)
            players.append(u)

    return {
        "host": admin,
        "adminOnlyTag": settings.admin_only_tag,
        "moderation": mod_state,
        "drift": checkpoints.get_baseline_drift(),
        "checkpoints": checkpoints.list_checkpoints(),
        "players": players,
        "activeMutation": llm_wallboard.get_active_mutation(),
        "gameMutators": game_mutators.get_all_game_states(),
        "gameHistory": game_mutators.list_game_history(20),
        "history": llm_wallboard.list_mutation_history(30),
        "laws": laws.list_laws(),
        "bend": bend_judge.get_bend_info(),
        "oracleConfig": llm_wallboard.get_oracle_config(),
        "games": board.snapshot().get("games", []),
    }


@app.post("/api/admin/freeze")
def api_admin_freeze(req: FreezeReq, admin: dict[str, Any] = Depends(auth.require_admin)):
    return {"ok": True, "moderation": llm_wallboard.set_prompts_frozen(admin, req.frozen)}


@app.post("/api/admin/reload-clients")
def api_admin_reload_clients(admin: dict[str, Any] = Depends(auth.require_admin)):
    board_hub.notify_sync("reload", {"reason": f"Reload triggered by Host {admin['tag']}"})
    return {"ok": True}


@app.post("/api/admin/checkpoints")
def api_admin_cp_create(req: CheckpointCreateReq, admin: dict[str, Any] = Depends(auth.require_admin)):
    cp = checkpoints.create_checkpoint(req.label, trigger="manual", author_tag=admin["tag"], pinned=req.pinned)
    board.push_event(f"📸 Host {admin['tag']} saved checkpoint: {cp['label']}", category="board")
    return {"ok": True, "checkpoint": cp}


@app.get("/api/admin/checkpoints/{cp_id}/diff")
def api_admin_cp_diff(cp_id: str, _admin: dict[str, Any] = Depends(auth.require_admin)):
    return checkpoints.diff_checkpoint(cp_id)


@app.post("/api/admin/checkpoints/{cp_id}/restore")
def api_admin_cp_restore(
    cp_id: str,
    req: CheckpointRestoreReq,
    request: Request,
    admin: dict[str, Any] = Depends(auth.require_admin),
):
    raw_tok = request.cookies.get(auth.SESSION_COOKIE)
    tok_hash = auth._hash_token(raw_tok) if raw_tok else None
    return checkpoints.restore_checkpoint(cp_id, mode=req.mode, actor=admin, active_session_token_hash=tok_hash)


@app.post("/api/admin/checkpoints/{cp_id}/pin")
def api_admin_cp_pin(cp_id: str, req: CheckpointPinReq, _admin: dict[str, Any] = Depends(auth.require_admin)):
    return {"ok": True, "checkpoint": checkpoints.set_checkpoint_pinned(cp_id, req.pinned)}


@app.delete("/api/admin/checkpoints/{cp_id}")
def api_admin_cp_delete(cp_id: str, _admin: dict[str, Any] = Depends(auth.require_admin)):
    return checkpoints.delete_checkpoint(cp_id)


@app.post("/api/admin/player/mute")
def api_admin_player_mute(req: MuteReq, admin: dict[str, Any] = Depends(auth.require_admin)):
    if req.userId == admin["id"] and req.muted:
        raise HTTPException(400, "You cannot mute yourself")
    mod = llm_wallboard.set_user_prompt_muted(admin, req.userId, req.muted)
    return {"ok": True, "moderation": mod}


@app.post("/api/admin/player/points")
def api_admin_player_points(req: AdminPointsReq, admin: dict[str, Any] = Depends(auth.require_admin)):
    delta = int(req.delta)
    if delta == 0 or abs(delta) > 50000:
        raise HTTPException(400, "Point delta must be between -50000 and +50000 (non-zero)")
    reason = f"Host ({admin['tag']}): {req.reason[:90]}"
    if delta > 0:
        # source='board' bypasses mini-game hourly cap
        bal = economy.award_points(req.userId, delta, "board", reason)
    else:
        with db_session() as conn:
            cur = economy.get_balance(req.userId, conn=conn)
            deduct = min(cur, abs(delta))
            bal = economy.spend_points(req.userId, deduct, "board", reason, conn=conn) if deduct > 0 else cur
    board_hub.notify_sync("state")
    return {"ok": True, "balance": bal}


@app.post("/api/admin/player/kick")
def api_admin_player_kick(req: KickReq, admin: dict[str, Any] = Depends(auth.require_admin)):
    if req.userId == admin["id"]:
        raise HTTPException(400, "Use Sign Out to end your own session")
    removed = auth.revoke_user_sessions(req.userId)
    return {"ok": True, "revoked": removed}


# ---- Frontend Pages ----

def _page(filename: str) -> FileResponse:
    return FileResponse(str(FRONTEND_DIR / filename), headers={"Cache-Control": "no-store"})


@app.get("/admin")
def page_admin(user: dict[str, Any] | None = Depends(auth.current_user_optional)):
    if not auth.is_host_admin(user):
        return HTMLResponse(
            "<!doctype html><html><body style='background:#0d0221;color:#fbeaff;font-family:sans-serif;padding:40px;text-align:center'>"
            "<h1>403 · Host Access Only</h1><p>This moderation console is restricted to the OMACON LAN Host.</p>"
            "<a href='/' style='color:#25e8ff'>Return to Player Hub</a></body></html>",
            status_code=403,
        )
    return _page("admin.html")


@app.get("/")
def page_root(mode: str | None = None):
    if mode == "tv":
        return _page("tv.html")
    return _page("hub.html")


@app.get("/tv")
def page_tv():
    return _page("tv.html")


@app.get("/board")
def page_board():
    return _page("tv.html")


@app.get("/game")
def page_blob():
    return _page("game.html")


@app.get("/td")
def page_td():
    return _page("td.html")


@app.get("/farm")
def page_farm():
    return _page("farm.html")


@app.get("/vampire")
def page_vampire():
    return _page("vampire.html")


@app.get("/pets")
def page_pets():
    return _page("pets.html")


@app.get("/siege")
def page_siege():
    return _page("siege.html")


@app.get("/studio")
def page_studio():
    return _page("studio.html")
