"""Two-tier Checkpointing Engine for OMACON LAN Hub & Wallboard.

Each checkpoint lives in `<db_dir>/checkpoints/<cp_id>/` and contains:
  - manifest.json     Metadata, trigger, pinned flag, file SHA-256 map, board summary
  - db.sqlite         WAL-safe hot SQLite backup (for Full Time-Machine Restore)
  - state_slice.json  Board state, active/historical wallboard mutations, and Laws (for Safe Restore)
  - files.tar.gz      Snapshot of frontend/ and app/games/ (for UI/game rollback & drift detection)

Restore modes:
  - "safe" (default): Reverts wallboard state, mutations, laws, and UI/game files while
                      preserving every player's Points, Night Farm, Vampire Coven, and Pets!
  - "full":           Reverts the entire SQLite DB and UI/game files (preserving the restoring
                      Host's active session so they stay logged in).
Every restore automatically creates a `pre-restore` checkpoint first so rollbacks are reversible.
"""
import hashlib
import io
import json
import os
import secrets
import shutil
import sqlite3
import tarfile
import time
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from app.config import ROOT_DIR, settings
from app.db import db_session, get_db_path, kv_get, kv_set
from app.ws_bridge import board_hub

SNAPSHOT_DIRS = ("frontend", "app/games")
IGNORE_PARTS = {"__pycache__", ".DS_Store"}
IGNORE_SUFFIXES = (".pyc", ".pyo")

# Keys in kv_store that belong to wallboard/rules/mutators state (reverted during Safe Restore).
# Runtime host settings like oracle_config and moderation_state are preserved across Safe Restore!
SAFE_KV_KEYS = {"board_state", "farm_weather", "game_mutators", "game_mutator_history"}


def _checkpoints_root() -> Path:
    root = get_db_path().parent / "checkpoints"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _snapshot_source_root() -> Path:
    """Base directory containing frontend/ and app/games/ (overridable in tests)."""
    override = os.environ.get("CHECKPOINT_FILES_ROOT", "").strip()
    return Path(override) if override else ROOT_DIR


def _iter_tracked_files(base: Path) -> list[tuple[str, Path]]:
    items: list[tuple[str, Path]] = []
    for rel_dir in SNAPSHOT_DIRS:
        d = base / rel_dir
        if not d.is_dir():
            continue
        for p in sorted(d.rglob("*")):
            if not p.is_file():
                continue
            if any(part in IGNORE_PARTS for part in p.parts):
                continue
            if p.suffix in IGNORE_SUFFIXES:
                continue
            rel = p.relative_to(base).as_posix()
            items.append((rel, p))
    return items


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def current_file_hashes(base: Path | None = None) -> dict[str, str]:
    src = base or _snapshot_source_root()
    return {rel: _sha256_file(p) for rel, p in _iter_tracked_files(src)}


def _build_files_archive(dest_tar: Path, base: Path) -> dict[str, str]:
    hashes: dict[str, str] = {}
    with tarfile.open(dest_tar, "w:gz") as tf:
        for rel, p in _iter_tracked_files(base):
            hashes[rel] = _sha256_file(p)
            tf.add(p, arcname=rel)
    return hashes


def _capture_state_slice(conn: sqlite3.Connection) -> dict[str, Any]:
    kv_rows = {}
    for k in SAFE_KV_KEYS:
        val = kv_get(conn, k)
        if val is not None:
            kv_rows[k] = val
    laws = [dict(r) for r in conn.execute("SELECT * FROM laws ORDER BY number ASC, created_at ASC").fetchall()]
    mutations = [dict(r) for r in conn.execute("SELECT * FROM wallboard_mutations ORDER BY created_at DESC LIMIT 60").fetchall()]
    return {
        "kv": kv_rows,
        "laws": laws,
        "wallboard_mutations": mutations,
    }


def _cp_dir(cp_id: str) -> Path:
    if not cp_id or "/" in cp_id or "\\" in cp_id or ".." in cp_id:
        raise HTTPException(400, "Invalid checkpoint ID")
    return _checkpoints_root() / cp_id


def _load_manifest(cp_dir: Path) -> dict[str, Any] | None:
    mf = cp_dir / "manifest.json"
    if not mf.is_file():
        return None
    try:
        return json.loads(mf.read_text(encoding="utf-8"))
    except Exception:
        return None


def create_checkpoint(
    label: str,
    *,
    trigger: str = "manual",
    author_tag: str = "System",
    pinned: bool = False,
) -> dict[str, Any]:
    """Create a full WAL-safe SQLite + state slice + UI/game files checkpoint."""
    clean_label = " ".join(str(label or "").split())[:80] or "Unnamed Checkpoint"
    now = time.time()
    cp_id = f"cp_{int(now)}_{secrets.token_hex(3)}"
    cp_dir = _checkpoints_root() / cp_id
    cp_dir.mkdir(parents=True, exist_ok=True)

    db_backup_path = cp_dir / "db.sqlite"
    slice_path = cp_dir / "state_slice.json"
    tar_path = cp_dir / "files.tar.gz"
    manifest_path = cp_dir / "manifest.json"

    try:
        with db_session() as conn:
            # 1. WAL-safe hot backup via sqlite3 backup API
            dest_conn = sqlite3.connect(str(db_backup_path))
            try:
                conn.backup(dest_conn)
            finally:
                dest_conn.close()

            # 2. Non-player state slice for Safe Restore
            state_slice = _capture_state_slice(conn)
            slice_path.write_text(json.dumps(state_slice, ensure_ascii=False, indent=2), encoding="utf-8")

            # Summary metadata
            user_cnt = int(conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"])
            active_laws = sum(1 for l in state_slice["laws"] if l.get("status") == "active")
            active_mut = next((m for m in state_slice["wallboard_mutations"] if m.get("status") == "active"), None)
            active_mood = ""
            active_prompt = ""
            if active_mut:
                try:
                    p = json.loads(active_mut.get("payload_json") or "{}")
                    active_mood = str(p.get("mood") or "")
                except Exception:
                    pass
                active_prompt = str(active_mut.get("prompt") or "")[:90]

        # 3. Archive frontend/ and app/games/
        src_root = _snapshot_source_root()
        file_hashes = _build_files_archive(tar_path, src_root)

        manifest = {
            "id": cp_id,
            "label": clean_label,
            "trigger": trigger,
            "authorTag": str(author_tag or "System")[:24],
            "createdAt": now,
            "pinned": bool(pinned),
            "userCount": user_cnt,
            "lawCount": active_laws,
            "activeMood": active_mood,
            "activePrompt": active_prompt,
            "fileCount": len(file_hashes),
            "dbBytes": db_backup_path.stat().st_size if db_backup_path.is_file() else 0,
            "filesBytes": tar_path.stat().st_size if tar_path.is_file() else 0,
            "fileHashes": file_hashes,
        }
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        shutil.rmtree(cp_dir, ignore_errors=True)
        raise

    prune_checkpoints(settings.checkpoint_max_unpinned)
    return _public_manifest(manifest)


def _public_manifest(m: dict[str, Any]) -> dict[str, Any]:
    out = dict(m)
    out.pop("fileHashes", None)
    return out


def list_checkpoints() -> list[dict[str, Any]]:
    root = _checkpoints_root()
    items: list[dict[str, Any]] = []
    for d in root.iterdir():
        if not d.is_dir():
            continue
        mf = _load_manifest(d)
        if mf:
            items.append(_public_manifest(mf))
    items.sort(key=lambda x: (1 if x.get("pinned") else 0, float(x.get("createdAt", 0))), reverse=True)
    return items


def ensure_boot_baseline() -> dict[str, Any] | None:
    """Create a pinned Clean Boot Baseline checkpoint if none exists yet."""
    existing = list_checkpoints()
    if any(cp.get("trigger") == "boot-baseline" for cp in existing):
        return None
    if existing:
        return None
    return create_checkpoint("Clean Boot Baseline", trigger="boot-baseline", author_tag="System", pinned=True)


def get_baseline_drift() -> dict[str, Any]:
    """Compare live frontend/ & app/games/ files against the pinned boot baseline (or oldest pinned)."""
    root = _checkpoints_root()
    baseline: dict[str, Any] | None = None
    for d in sorted(root.iterdir()):
        if not d.is_dir():
            continue
        mf = _load_manifest(d)
        if not mf:
            continue
        if mf.get("trigger") == "boot-baseline":
            baseline = mf
            break
        if mf.get("pinned") and baseline is None:
            baseline = mf
    if baseline is None:
        return {"hasBaseline": False, "baselineId": None, "changedFiles": 0, "added": [], "modified": [], "removed": []}
    diff = _diff_files(baseline.get("fileHashes") or {})
    return {
        "hasBaseline": True,
        "baselineId": baseline["id"],
        "baselineLabel": baseline["label"],
        "changedFiles": len(diff["added"]) + len(diff["modified"]) + len(diff["removed"]),
        **diff,
    }


def _diff_files(saved_hashes: dict[str, str], base: Path | None = None) -> dict[str, list[str]]:
    live = current_file_hashes(base)
    saved_keys = set(saved_hashes.keys())
    live_keys = set(live.keys())
    added = sorted(live_keys - saved_keys)
    removed = sorted(saved_keys - live_keys)
    modified = sorted(k for k in (saved_keys & live_keys) if saved_hashes[k] != live[k])
    return {"added": added, "modified": modified, "removed": removed}


def diff_checkpoint(cp_id: str) -> dict[str, Any]:
    cp_dir = _cp_dir(cp_id)
    mf = _load_manifest(cp_dir)
    if not mf:
        raise HTTPException(404, "Checkpoint not found")

    file_diff = _diff_files(mf.get("fileHashes") or {})
    slice_path = cp_dir / "state_slice.json"
    saved_slice = json.loads(slice_path.read_text(encoding="utf-8")) if slice_path.is_file() else {}

    with db_session() as conn:
        live_slice = _capture_state_slice(conn)

    saved_laws = {l["title"] for l in saved_slice.get("laws", []) if l.get("status") == "active"}
    live_laws = {l["title"] for l in live_slice.get("laws", []) if l.get("status") == "active"}

    saved_mut = next((m for m in saved_slice.get("wallboard_mutations", []) if m.get("status") == "active"), None)
    live_mut = next((m for m in live_slice.get("wallboard_mutations", []) if m.get("status") == "active"), None)

    return {
        "checkpoint": _public_manifest(mf),
        "files": file_diff,
        "pythonChanged": any(p.startswith("app/") for p in file_diff["added"] + file_diff["modified"] + file_diff["removed"]),
        "frontendChanged": any(p.startswith("frontend/") for p in file_diff["added"] + file_diff["modified"] + file_diff["removed"]),
        "lawsAddedSince": sorted(live_laws - saved_laws),
        "lawsRemovedSince": sorted(saved_laws - live_laws),
        "savedActiveMutation": saved_mut.get("prompt") if saved_mut else None,
        "liveActiveMutation": live_mut.get("prompt") if live_mut else None,
    }


def _restore_files_from_archive(cp_dir: Path, saved_hashes: dict[str, str]) -> dict[str, Any]:
    tar_path = cp_dir / "files.tar.gz"
    src_root = _snapshot_source_root()
    diff = _diff_files(saved_hashes, src_root)
    if not (diff["added"] or diff["modified"] or diff["removed"]):
        return {"restoredFiles": 0, "removedFiles": 0, "frontendChanged": False, "pythonChanged": False}

    # Remove extra untracked files added inside SNAPSHOT_DIRS since the checkpoint
    removed_cnt = 0
    for rel in diff["added"]:
        if not any(rel.startswith(d + "/") for d in SNAPSHOT_DIRS):
            continue
        target = (src_root / rel).resolve()
        if str(target).startswith(str(src_root.resolve()) + os.sep) and target.is_file():
            target.unlink()
            removed_cnt += 1

    # Extract modified & missing files safely from files.tar.gz
    need_extract = set(diff["modified"]) | set(diff["removed"])
    restored_cnt = 0
    if need_extract and tar_path.is_file():
        root_resolved = src_root.resolve()
        with tarfile.open(tar_path, "r:gz") as tf:
            for member in tf.getmembers():
                if not member.isfile():
                    continue
                rel = member.name.lstrip("./")
                if rel not in need_extract:
                    continue
                if not any(rel.startswith(d + "/") for d in SNAPSHOT_DIRS):
                    continue
                dest = (src_root / rel).resolve()
                if not str(dest).startswith(str(root_resolved) + os.sep):
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                fobj = tf.extractfile(member)
                if fobj is not None:
                    dest.write_bytes(fobj.read())
                    restored_cnt += 1

    all_touched = diff["added"] + diff["modified"] + diff["removed"]
    return {
        "restoredFiles": restored_cnt,
        "removedFiles": removed_cnt,
        "frontendChanged": any(p.startswith("frontend/") for p in all_touched),
        "pythonChanged": any(p.startswith("app/") for p in all_touched),
    }


def restore_checkpoint(
    cp_id: str,
    *,
    mode: str = "safe",
    actor: dict[str, Any],
    active_session_token_hash: str | None = None,
) -> dict[str, Any]:
    """Restore a checkpoint in 'safe' (board/UI/laws only) or 'full' (entire DB + files) mode."""
    if mode not in ("safe", "full"):
        raise HTTPException(400, "Restore mode must be 'safe' or 'full'")

    cp_dir = _cp_dir(cp_id)
    mf = _load_manifest(cp_dir)
    if not mf:
        raise HTTPException(404, "Checkpoint not found")

    # 1. Always capture a safety pre-restore checkpoint first so any rollback is reversible!
    safety_cp = create_checkpoint(
        f"Pre-restore before '{mf['label']}'",
        trigger="pre-restore",
        author_tag=actor.get("tag", "Host"),
        pinned=False,
    )

    if mode == "safe":
        slice_path = cp_dir / "state_slice.json"
        if not slice_path.is_file():
            raise HTTPException(500, "Checkpoint is missing state_slice.json")
        saved = json.loads(slice_path.read_text(encoding="utf-8"))

        with db_session() as conn:
            # Restore board/weather/game_mutators kv_store entries (and clear keys absent from snapshot)
            saved_kv = saved.get("kv", {})
            for k in SAFE_KV_KEYS:
                if k in saved_kv:
                    kv_set(conn, k, saved_kv[k])
                elif k != "board_state":
                    conn.execute("DELETE FROM kv_store WHERE key = ?", (k,))

            # Restore Laws table
            conn.execute("DELETE FROM laws")
            for l in saved.get("laws", []):
                conn.execute(
                    """INSERT INTO laws
                       (id, number, title, body, author_id, author_tag, status, votes_for_json, votes_against_json, created_at, ratified_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        l["id"], l["number"], l["title"], l["body"], l.get("author_id"), l["author_tag"],
                        l["status"], l.get("votes_for_json", "[]"), l.get("votes_against_json", "[]"),
                        l["created_at"], l.get("ratified_at"),
                    ),
                )

            # Restore wallboard_mutations (only for users that still exist, or preserve FK safely)
            existing_users = {r["id"] for r in conn.execute("SELECT id FROM users").fetchall()}
            conn.execute("DELETE FROM wallboard_mutations")
            for m in saved.get("wallboard_mutations", []):
                if m["user_id"] not in existing_users:
                    continue
                conn.execute(
                    """INSERT INTO wallboard_mutations
                       (id, user_id, user_tag, prompt, cost, provider, model, status, law_verdict, summary, payload_json, created_at, expires_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        m["id"], m["user_id"], m["user_tag"], m["prompt"], m["cost"], m["provider"], m["model"],
                        m["status"], m.get("law_verdict", ""), m.get("summary", ""), m.get("payload_json", "{}"),
                        m["created_at"], m["expires_at"],
                    ),
                )
    else:
        # Full Time-Machine Restore via SQLite online backup API
        db_backup_path = cp_dir / "db.sqlite"
        if not db_backup_path.is_file():
            raise HTTPException(500, "Checkpoint is missing db.sqlite")

        # Preserve current Host user + session so the admin stays logged in after restoring an older DB!
        preserved_user = None
        preserved_session = None
        with db_session() as conn:
            u_row = conn.execute("SELECT * FROM users WHERE id = ?", (actor["id"],)).fetchone()
            if u_row:
                preserved_user = dict(u_row)
            if active_session_token_hash:
                s_row = conn.execute("SELECT * FROM sessions WHERE token_hash = ?", (active_session_token_hash,)).fetchone()
                if s_row:
                    preserved_session = dict(s_row)

            src_conn = sqlite3.connect(str(db_backup_path))
            try:
                src_conn.backup(conn)
            finally:
                src_conn.close()

            # Re-ensure Host admin account & session exist if snapshot predated their login
            if preserved_user:
                exists = conn.execute("SELECT id FROM users WHERE id = ?", (preserved_user["id"],)).fetchone()
                if not exists:
                    cols = list(preserved_user.keys())
                    conn.execute(
                        f"INSERT OR IGNORE INTO users ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
                        [preserved_user[c] for c in cols],
                    )
            if preserved_session:
                conn.execute(
                    """INSERT OR REPLACE INTO sessions(token_hash, user_id, device_label, created_at, expires_at, last_seen_at)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (
                        preserved_session["token_hash"], preserved_session["user_id"],
                        preserved_session["device_label"], preserved_session["created_at"],
                        preserved_session["expires_at"], time.time(),
                    ),
                )

    # 2. Restore UI & Game files from snapshot archive and refresh in-memory game mutator cache
    file_res = _restore_files_from_archive(cp_dir, mf.get("fileHashes") or {})
    try:
        from app import game_mutators
        game_mutators.invalidate_cache()
    except Exception:
        pass

    # 3. Notify TVs & browsers live!
    from app.board import push_event
    push_event(f"⏪ Host {actor['tag']} restored checkpoint: {mf['label']} ({mode})", category="board")
    if file_res["frontendChanged"]:
        board_hub.notify_sync("reload", {"reason": f"Checkpoint restored: {mf['label']}"})
    else:
        board_hub.notify_sync("state")

    return {
        "ok": True,
        "mode": mode,
        "restored": _public_manifest(mf),
        "safetyCheckpoint": safety_cp,
        "files": file_res,
        "restartRecommended": bool(file_res["pythonChanged"]),
    }


def set_checkpoint_pinned(cp_id: str, pinned: bool) -> dict[str, Any]:
    cp_dir = _cp_dir(cp_id)
    mf = _load_manifest(cp_dir)
    if not mf:
        raise HTTPException(404, "Checkpoint not found")
    mf["pinned"] = bool(pinned)
    (cp_dir / "manifest.json").write_text(json.dumps(mf, ensure_ascii=False, indent=2), encoding="utf-8")
    return _public_manifest(mf)


def delete_checkpoint(cp_id: str) -> dict[str, Any]:
    cp_dir = _cp_dir(cp_id)
    mf = _load_manifest(cp_dir)
    if not mf:
        raise HTTPException(404, "Checkpoint not found")
    if mf.get("pinned"):
        raise HTTPException(400, "Unpin this checkpoint before deleting it")
    shutil.rmtree(cp_dir, ignore_errors=True)
    return {"ok": True, "deleted": cp_id}


def prune_checkpoints(max_unpinned: int = 40) -> int:
    root = _checkpoints_root()
    unpinned: list[tuple[float, Path]] = []
    for d in root.iterdir():
        if not d.is_dir():
            continue
        mf = _load_manifest(d)
        if not mf or mf.get("pinned"):
            continue
        unpinned.append((float(mf.get("createdAt", 0)), d))
    unpinned.sort(key=lambda x: x[0], reverse=True)
    removed = 0
    for _, old_dir in unpinned[max(1, int(max_unpinned)):]:
        shutil.rmtree(old_dir, ignore_errors=True)
        removed += 1
    return removed
