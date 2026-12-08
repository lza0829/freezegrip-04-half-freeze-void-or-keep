from __future__ import annotations
import json
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.config import (
    HALF_CRACK_DIR,
    HALF_VOID_DIR,
    HALF_HEARTBEAT_TTL,
    half_token_for,
)
from app.db import db, one, rows, log

# 同一进程内对同一 token 的状态迁移再加一道锁；跨进程由 SQLite 条件更新 + busy_timeout 兜底。
_TOKEN_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


class HalfNotFound(ValueError):
    """半截冻号不存在。"""


class HalfConflict(ValueError):
    """半截卷已了结或与当前状态冲突，不能再做该迁移。"""


def _lock_for(token: str) -> threading.Lock:
    with _LOCKS_GUARD:
        lk = _TOKEN_LOCKS.get(token)
        if lk is None:
            lk = threading.Lock()
            _TOKEN_LOCKS[token] = lk
        return lk


def _now_full() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")


def _now_compact() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")


def _parse_ts(s: str | None) -> datetime | None:
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def token_map() -> dict[str, str]:
    from app.config import HALF_TOKEN_BY_GROUP

    return dict(HALF_TOKEN_BY_GROUP)


def _track_for_policy(con, group_id: str) -> tuple[str, int]:
    pol = one(con, "SELECT * FROM policy WHERE id=1")
    rollback = int(pol["half_freeze_rollback"] if pol else 1)
    # 听法钉「半截挂起回卷」开 -> 断会话整组退回未冻（void 口）；
    # 关 -> 保留半截冻裂缝（crack 口）。档位在开启确认条时快照，中途改钉不串档。
    return ("void" if rollback else "crack"), rollback


def _dto(r: dict) -> dict:
    return {
        "id": r["id"],
        "token": r["token"],
        "group_id": r["group_id"],
        "attempt": r["attempt"],
        "half_ref": f"{r['token']}#a{r['attempt']:03d}",
        "phase": r["phase"],
        "track": r["track"],
        "run_id": r["run_id"],
        "session_id": r["session_id"],
        "reason": r["reason"],
        "evidence_file": r["evidence_file"],
        "detail": r["detail"],
        "created_at": r["created_at"],
        "last_beat": r["last_beat"],
        "disconnected_at": r["disconnected_at"],
        "resolved_at": r["resolved_at"],
    }


def _get_latest(con, token: str) -> dict | None:
    return one(con, "SELECT * FROM half_freeze WHERE token=? ORDER BY id DESC LIMIT 1", (token,))


def _get_by_ref(con, token: str, attempt: int | None = None) -> dict | None:
    if attempt is None:
        return _get_latest(con, token)
    return one(con, "SELECT * FROM half_freeze WHERE token=? AND attempt=?", (token, attempt))


def current_half_for_group(con, group_id: str) -> dict | None:
    """冻态钉/组册用的当前半截卷投影：取该组最新一集。

    半截卷是按次追加的剧集日志（同号 half-frz-jia 可有 a001/a002…）。
    冻态钉是「当前姿态」投影，跟最新一集走：最新一集 cracked -> 半截冻，
    voided -> 干净未冻，confirming -> 确认中，committed 时冻态位优先显示冻结。
    更早未销缝的 cracked 历史不在这里盖过最新姿态，但仍由 /合缝 half_cracks
    全量登记并逐条解释，不会丢。
    """
    return one(
        con,
        "SELECT * FROM half_freeze WHERE group_id=? ORDER BY id DESC LIMIT 1",
        (group_id,),
    )


def pin_state_for(con, group_id: str, frozen: int) -> str:
    if frozen:
        return "冻结"
    h = current_half_for_group(con, group_id)
    if h and h["phase"] == "cracked":
        return "半截冻"
    return "未冻"


def half_summary(con, group_id: str) -> dict | None:
    h = current_half_for_group(con, group_id)
    return _dto(h) if h else None


def list_half(limit: int = 100) -> list[dict]:
    with db() as con:
        return [_dto(r) for r in rows(con, "SELECT * FROM half_freeze ORDER BY id DESC LIMIT ?", (limit,))]


def get_half(token: str, attempt: int | None = None) -> dict:
    with db() as con:
        r = _get_by_ref(con, token, attempt)
        if not r:
            raise HalfNotFound(f"半截冻号不存在: {token}")
        return _dto(r)


def half_config() -> dict:
    return {
        "heartbeat_ttl_seconds": HALF_HEARTBEAT_TTL,
        "test_hooks": False,  # 由路由层覆盖，避免服务层依赖环境判断展示
        "void_dir": str(HALF_VOID_DIR),
        "crack_dir": str(HALF_CRACK_DIR),
        "tokens": token_map(),
    }


# ---------------------------------------------------------------- 证据落盘

def _slug(s: str) -> str:
    s = re.sub(r"[^0-9A-Za-z_-]+", "-", (s or "").strip())
    return s.strip("-")[:80] or "run"


def _state_after(con, group_id: str) -> dict:
    fs = one(con, "SELECT * FROM freeze_state WHERE group_id=?", (group_id,))
    tasks = rows(con, "SELECT id, state FROM tasks WHERE group_id=? ORDER BY id", (group_id,))
    frozen = int(fs["frozen"]) if fs else 0
    return {
        "freeze_state_frozen": frozen,
        "pin_state": pin_state_for(con, group_id, frozen),
        "tasks": tasks,
    }


def _write_evidence(directory: Path, payload: dict, token: str, attempt: int, run_id: str) -> str:
    directory.mkdir(parents=True, exist_ok=True)
    base = f"{token}-a{attempt:03d}-{_slug(run_id) or _now_compact()}"
    fname = f"{base}.json"
    path = directory / fname
    if path.exists():
        fname = f"{base}-{secrets.token_hex(3)}.json"
        path = directory / fname
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return fname


def _evidence_payload(r: dict, disposition: str, reason: str, con) -> dict:
    return {
        "schema": "freezegrip/half-frz-evidence/1",
        "token": r["token"],
        "group_id": r["group_id"],
        "attempt": r["attempt"],
        "half_ref": f"{r['token']}#a{r['attempt']:03d}",
        "run_id": r["run_id"],
        "session_id": r["session_id"],
        "track": r["track"],
        "disposition": disposition,
        "reason": reason,
        "created_at": r["created_at"],
        "resolved_at": _now_full(),
        "policy_half_freeze_rollback": 1 if r["track"] == "void" else 0,
        "state_after": _state_after(con, r["group_id"]),
        "seam_explanation": _seam_explanation(r, disposition),
    }


def _seam_explanation(r: dict, disposition: str) -> str:
    ref = f"{r['token']}#a{r['attempt']:03d}"
    if disposition == "rolled_back_unfrozen":
        return (
            f"{ref} 二次确认条未提交即断会话，按听法「半截挂起回卷」整组退回未冻；"
            "冻态钉为干净未冻，任务表全部运行，无挂起成功事记。"
        )
    if disposition == "crack_visible":
        return (
            f"{ref} 二次确认条未提交即断会话，按听法关闭回卷，保留半截冻裂缝；"
            "冻态钉读作「半截冻」而非干净未冻，整组正式冻结尚未提交，任务表仍为运行，"
            "等待重连后在半截冻窗口续提合缝或显式回卷销缝。"
        )
    if disposition == "manual_cancel_void":
        return f"{ref} 确认条上显式取消，整笔半截挂起作废，组保持未冻。"
    if disposition == "crack_sealed_to_void":
        return f"{ref} 半截裂缝经重连后显式回卷销缝，裂缝解除，组回到未冻。"
    return f"{ref} 半截挂起已了结（{disposition}）。"


def _resolve_to_track(con, r: dict, reason: str, *, force_void: bool = False,
                       disposition: str | None = None) -> dict:
    """在已开启事务内把一条 confirming 卷按档位了结，并写对应口的证据。

    调用方必须已经持有 token 锁并确认 phase=confirming（销缝路径例外：
    它作用于 cracked 卷并强制走 void 口）。返回更新后的行（dict）。
    """
    track = "void" if force_void else r["track"]
    now = _now_full()
    if track == "void":
        if disposition is None:
            disposition = "manual_cancel_void" if reason == "manual_cancel" else "rolled_back_unfrozen"
        # 先落阶段迁移，再拍 state_after 快照：证据必须记录「了结后」的钉态/任务，
        # 否则快照读到的仍是 resolving 前的 confirming（投影为未冻），与终态自相矛盾。
        con.execute(
            "UPDATE half_freeze SET phase='voided', resolved_at=? WHERE id=?",
            (now, r["id"]),
        )
        payload = _evidence_payload(r, disposition, reason, con)
        fname = _write_evidence(HALF_VOID_DIR, payload, r["token"], r["attempt"], r["run_id"])
        con.execute(
            "UPDATE half_freeze SET evidence_file=?, detail=? WHERE id=?",
            (fname, payload["seam_explanation"], r["id"]),
        )
        log(con, "半截回卷", f"{r['token']}#a{r['attempt']:03d} {reason}：整组退回未冻，证据 {fname}")
    else:
        disposition = "crack_visible"
        con.execute(
            "UPDATE half_freeze SET phase='cracked', resolved_at=? WHERE id=?",
            (now, r["id"]),
        )
        payload = _evidence_payload(r, disposition, reason, con)
        fname = _write_evidence(HALF_CRACK_DIR, payload, r["token"], r["attempt"], r["run_id"])
        con.execute(
            "UPDATE half_freeze SET evidence_file=?, detail=? WHERE id=?",
            (fname, payload["seam_explanation"], r["id"]),
        )
        log(con, "半截裂缝", f"{r['token']}#a{r['attempt']:03d} {reason}：留半截冻裂缝，证据 {fname}")
    return one(con, "SELECT * FROM half_freeze WHERE id=?", (r["id"],))


# ---------------------------------------------------------------- 生命周期

def begin(group_id: str, session_id: str = "", run_id: str = "", reason: str = "") -> dict:
    with db() as con:
        g = one(con, "SELECT * FROM groups WHERE id=?", (group_id,))
        if not g:
            raise HalfNotFound(f"进程组不存在: {group_id}")
        token = half_token_for(group_id, g["name"])
        track, rollback = _track_for_policy(con, group_id)

        # 同组仍有一条确认中的卷：复用，保证确认条上的 half-frz 号稳定、不重复开卷。
        active = one(
            con,
            "SELECT * FROM half_freeze WHERE group_id=? AND phase='confirming' ORDER BY id DESC LIMIT 1",
            (group_id,),
        )
        now = _now_full()
        if active:
            con.execute(
                "UPDATE half_freeze SET session_id=?, run_id=?, reason=?, last_beat=? WHERE id=?",
                (session_id or active["session_id"], run_id or active["run_id"], reason or active["reason"], now, active["id"]),
            )
            r = one(con, "SELECT * FROM half_freeze WHERE id=?", (active["id"],))
            log(con, "半截确认", f"{token}#a{r['attempt']:03d} 确认条复用（档={'回卷' if track == 'void' else '留裂'}）")
            out = _dto(r)
            out["reused"] = True
            out["policy_half_freeze_rollback"] = rollback
            out["heartbeat_ttl_seconds"] = HALF_HEARTBEAT_TTL
            return out

        attempt_row = one(con, "SELECT COALESCE(MAX(attempt),0) AS m FROM half_freeze WHERE token=?", (token,))
        attempt = int(attempt_row["m"]) + 1
        cur = con.execute(
            """
            INSERT INTO half_freeze(token, group_id, attempt, phase, track, run_id, session_id,
                                    reason, created_at, last_beat)
            VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            (token, group_id, attempt, "confirming", track, run_id, session_id, reason or "二次确认挂起", now, now),
        )
        rid = cur.lastrowid
        r = one(con, "SELECT * FROM half_freeze WHERE id=?", (rid,))
        log(
            con,
            "半截确认",
            f"{token}#a{attempt:03d} 二次确认条已弹出，未提交；断会话档={'回未冻(void)' if track == 'void' else '留半截(crack)'}",
        )
        out = _dto(r)
        out["reused"] = False
        out["policy_half_freeze_rollback"] = rollback
        out["heartbeat_ttl_seconds"] = HALF_HEARTBEAT_TTL
        return out


def heartbeat(token: str, session_id: str = "") -> dict:
    lk = _lock_for(token)
    with lk:
        with db() as con:
            r = _get_latest(con, token)
            if not r:
                raise HalfNotFound(f"半截冻号不存在: {token}")
            if r["phase"] != "confirming":
                raise HalfConflict(f"{token} 当前阶段为 {r['phase']}，确认条已不在")
            con.execute("UPDATE half_freeze SET last_beat=? WHERE id=?", (_now_full(), r["id"]))
            return _dto(one(con, "SELECT * FROM half_freeze WHERE id=?", (r["id"],)))


def disconnect(token: str, session_id: str = "", hold_ms: int = 0) -> dict:
    """显式断会话/导航离开（pagehide keepalive 或夹具调用）。

    若确认条仍未提交，按开启时快照档位当场了结到 void 或 crack 口；
    若提交已经抢先完成/已了结，幂等返回当前卷，绝不回滚正式冻结。
    hold_ms 仅验收钩子（HALF_TEST_HOOKS=1）：在持有 token 锁、已标记断连后、
    状态迁移前停留，制造「断连请求未返回时另一线程点提交」的真实重叠。
    """
    lk = _lock_for(token)
    with lk:
        with db() as con:
            r = _get_latest(con, token)
            if not r:
                raise HalfNotFound(f"半截冻号不存在: {token}")
            if r["phase"] != "confirming":
                return _dto(r)
            con.execute("UPDATE half_freeze SET disconnected_at=? WHERE id=?", (_now_full(), r["id"]))
            if hold_ms and hold_ms > 0:
                time.sleep(min(int(hold_ms), 2000) / 1000.0)
            r = one(con, "SELECT * FROM half_freeze WHERE id=?", (r["id"],))
            r2 = _resolve_to_track(con, r, "disconnect_unsubmitted")
            return _dto(r2)


def cancel(token: str) -> dict:
    """确认条上的显式取消：无论快照档位，一律走 void 口作废。"""
    lk = _lock_for(token)
    with lk:
        with db() as con:
            r = _get_latest(con, token)
            if not r:
                raise HalfNotFound(f"半截冻号不存在: {token}")
            if r["phase"] == "voided":
                return _dto(r)
            if r["phase"] != "confirming":
                raise HalfConflict(f"{token} 当前阶段为 {r['phase']}，不能在确认条上取消")
            r2 = _resolve_to_track(con, r, "manual_cancel", force_void=True)
            return _dto(r2)


def recover(session_id: str = "") -> dict:
    """重连恢复：扫出已断连或心跳超时的 confirming 孤儿卷，按各自快照档位了结。

    前端每次进入挂起手/半截冻窗口时调用；kill 前端进程后重开也只认这里之后的态。
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(seconds=HALF_HEARTBEAT_TTL)).strftime(
        "%Y-%m-%d %H:%M:%S.%f"
    )
    recovered: list[dict] = []
    with db() as con:
        orphans = rows(
            con,
            """
            SELECT * FROM half_freeze
            WHERE phase='confirming'
              AND (disconnected_at IS NOT NULL OR last_beat < ?)
            ORDER BY id
            """,
            (cutoff,),
        )
        for r in orphans:
            lk = _lock_for(r["token"])
            # 锁在事务外获取会更稳；这里同线程内可重入？threading.Lock 不可重入，
            # 但 recover 持有 con 期间获取的是另一个 token 的锁且不会与本线程其他获取嵌套。
            with lk:
                fresh = one(con, "SELECT * FROM half_freeze WHERE id=?", (r["id"],))
                if not fresh or fresh["phase"] != "confirming":
                    continue
                stale = fresh["disconnected_at"] is not None or fresh["last_beat"] < cutoff
                if not stale:
                    continue
                reason = "reconnect_recovery_disconnect" if fresh["disconnected_at"] is not None else "reconnect_recovery_heartbeat_timeout"
                resolved = _resolve_to_track(con, fresh, reason)
                recovered.append(_dto(resolved))
    return {"recovered": recovered, "count": len(recovered), "ttl_seconds": HALF_HEARTBEAT_TTL}


def commit(token: str, session_id: str = "") -> dict:
    """确认条上点「确认提交挂起」：条件认领 confirming 卷并在同一事务内正式整组冻结。

    与断会话/恢复竞争时，只有条件 UPDATE 赢的一方能落态；输方得到 409 或看到终态。
    """
    lk = _lock_for(token)
    with lk:
        with db() as con:
            r = _get_latest(con, token)
            if not r:
                raise HalfNotFound(f"半截冻号不存在: {token}")
            if r["phase"] != "confirming":
                raise HalfConflict(f"{token} 当前阶段为 {r['phase']}，确认条已了结，提交未生效")

            g = one(con, "SELECT * FROM groups WHERE id=?", (r["group_id"],))
            if not g:
                raise HalfNotFound(f"进程组不存在: {r['group_id']}")
            fs = one(con, "SELECT * FROM freeze_state WHERE group_id=?", (r["group_id"],))
            if fs and fs["frozen"]:
                raise HalfConflict(f"{r['group_id']} 已处于冻结态，不能重复提交挂起")

            now = _now_full()
            cur = con.execute(
                "UPDATE half_freeze SET phase='committed', resolved_at=?, detail=? WHERE id=? AND phase='confirming'",
                (now, f"{token}#a{r['attempt']:03d} 确认条提交，整组正式冻结", r["id"]),
            )
            if cur.rowcount != 1:
                raise HalfConflict(f"{token} 确认条状态已被并发迁移，提交落败")

            reason = f"二次确认提交 {token}#a{r['attempt']:03d}"
            con.execute(
                "UPDATE freeze_state SET frozen=1, since=?, reason=? WHERE group_id=?",
                (now, reason, r["group_id"]),
            )
            con.execute("UPDATE tasks SET state='冻结' WHERE group_id=?", (r["group_id"],))
            log(con, "挂起", f"{r['group_id']} 已冻结（{token}#a{r['attempt']:03d} 二次确认提交）")
            log(con, "半截提交", f"{token}#a{r['attempt']:03d} 确认条提交成功，半卷合为整冻")
            fs_now = one(con, "SELECT * FROM freeze_state WHERE group_id=?", (r["group_id"],))
            h_now = one(con, "SELECT * FROM half_freeze WHERE id=?", (r["id"],))
            return {"half": _dto(h_now), "freeze_state": fs_now}


def seal_commit(token: str, attempt: int | None = None) -> dict:
    """重连后在半截冻窗口对指定 cracked 卷「续提合缝」：补完正式整组冻结。"""
    lk = _lock_for(token)
    with lk:
        with db() as con:
            r = _get_by_ref(con, token, attempt)
            if not r:
                raise HalfNotFound(f"半截冻号不存在: {token}#{attempt if attempt is not None else 'latest'}")
            if r["phase"] != "cracked":
                raise HalfConflict(f"{token}#a{r['attempt']:03d} 当前阶段为 {r['phase']}，仅留裂缝卷可续提")
            fs = one(con, "SELECT * FROM freeze_state WHERE group_id=?", (r["group_id"],))
            if fs and fs["frozen"]:
                raise HalfConflict(f"{r['group_id']} 已冻结")
            now = _now_full()
            cur = con.execute(
                "UPDATE half_freeze SET phase='committed', resolved_at=?, detail=? WHERE id=? AND phase='cracked'",
                (now, f"{r['token']}#a{r['attempt']:03d} 裂缝续提，合缝为整冻", r["id"]),
            )
            if cur.rowcount != 1:
                raise HalfConflict(f"{token} 裂缝卷已被并发迁移")
            con.execute(
                "UPDATE freeze_state SET frozen=1, since=?, reason=? WHERE group_id=?",
                (now, f"裂缝续提 {r['token']}#a{r['attempt']:03d}", r["group_id"]),
            )
            con.execute("UPDATE tasks SET state='冻结' WHERE group_id=?", (r["group_id"],))
            log(con, "挂起", f"{r['group_id']} 已冻结（{r['token']}#a{r['attempt']:03d} 裂缝续提合缝）")
            log(con, "半截合缝", f"{r['token']}#a{r['attempt']:03d} 留裂卷续提，裂缝合拢")
            return {"half": _dto(one(con, "SELECT * FROM half_freeze WHERE id=?", (r["id"],))),
                    "freeze_state": one(con, "SELECT * FROM freeze_state WHERE group_id=?", (r["group_id"],))}


def seal_void(token: str, attempt: int | None = None) -> dict:
    """重连后在半截冻窗口对指定 cracked 卷「回卷销缝」：裂缝解除，组回未冻，落 void 口补证。"""
    lk = _lock_for(token)
    with lk:
        with db() as con:
            r = _get_by_ref(con, token, attempt)
            if not r:
                raise HalfNotFound(f"半截冻号不存在: {token}#{attempt if attempt is not None else 'latest'}")
            if r["phase"] != "cracked":
                raise HalfConflict(f"{token}#a{r['attempt']:03d} 当前阶段为 {r['phase']}，仅留裂缝卷可销缝")
            r2 = _resolve_to_track(
                con, r, "crack_sealed_to_void",
                force_void=True, disposition="crack_sealed_to_void",
            )
            return _dto(r2)


def wait_terminal(token: str, timeout: float = 10.0, interval: float = 0.1) -> dict:
    """验收脚本用：等 token 最新卷进入终态。"""
    deadline = time.monotonic() + timeout
    while True:
        h = get_half(token)
        if h["phase"] in ("voided", "cracked", "committed"):
            return h
        if time.monotonic() >= deadline:
            return h
        time.sleep(interval)


def list_evidence() -> dict:
    """列出 void/crack 两口落盘的证据 JSON（断会话恢复的实物落点）。"""
    def _scan(directory: Path, mouth: str) -> list[dict]:
        directory.mkdir(parents=True, exist_ok=True)
        items = []
        for p in sorted(directory.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
            item: dict = {"mouth": mouth, "file": p.name, "mtime": datetime.fromtimestamp(
                p.stat().st_mtime, tz=timezone.utc
            ).strftime("%Y-%m-%d %H:%M:%S")}
            try:
                item["payload"] = json.loads(p.read_text(encoding="utf-8"))
            except Exception as e:  # 证据损坏也要可见，不能静默吞
                item["parse_error"] = str(e)
            items.append(item)
        return items

    return {
        "void_dir": str(HALF_VOID_DIR),
        "crack_dir": str(HALF_CRACK_DIR),
        "void": _scan(HALF_VOID_DIR, "void"),
        "crack": _scan(HALF_CRACK_DIR, "crack"),
    }
