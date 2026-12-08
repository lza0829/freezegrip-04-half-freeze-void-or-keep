#!/usr/bin/env python3
"""Freezegrip「半截冻」验收袋共享库（仅 Python 标准库）。

所有验袋/fixture 都通过与前端完全相同的 HTTP 协议驱动后端：
开启二次确认条 -> 心跳/断连/提交/取消 -> 重连恢复 -> 并核
挂起手、半截回卷、冻态钉、任务表、冻组合缝与 half_frz_void/、half_frz_crack/ 两口证据。
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent
TOKENS = {"grp-alpha": "half-frz-jia", "grp-beta": "half-frz-yi"}


class BagFail(RuntimeError):
    pass


class Client:
    def __init__(self, base: str | None = None):
        self.base = (
            base
            or os.environ.get("BASE_URL")
            or os.environ.get("API_URL")
            or "http://127.0.0.1:14300"
        ).rstrip("/")

    def call(self, method: str, path: str, body=None, timeout: float = 30):
        url = self.base + "/api" + quote(path, safe="/?=&")
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                txt = r.read().decode("utf-8", "replace")
                return r.status, (json.loads(txt) if txt else None)
        except urllib.error.HTTPError as e:
            txt = e.read().decode("utf-8", "replace")
            try:
                return e.code, json.loads(txt)
            except Exception:
                return e.code, {"detail": txt}
        except Exception as e:  # 连接级错误也要以可断言的形式返回
            return 0, {"detail": f"CLIENT_ERROR: {e}"}

    def get(self, path):
        return self.call("GET", path)

    def post(self, path, body=None):
        return self.call("POST", path, {} if body is None else body)

    def put(self, path, body):
        return self.call("PUT", path, body)

    def wait_health(self, tries: int = 80) -> bool:
        for _ in range(tries):
            st, _ = self.call("GET", "/健康", timeout=3)
            if st == 200:
                return True
            time.sleep(0.5)
        return False

    # ---- 领域便捷封装 ----
    def config(self) -> dict:
        return self.get("/半截/配置")[1]

    def set_policy(self, rollback: bool, cross_block: bool = True) -> dict:
        body = {
            "signal_fate": "积压待解冻",
            "write_fate": "挂起保留",
            "half_freeze_rollback": bool(rollback),
            "cross_group_block": bool(cross_block),
        }
        st, p = self.put("/策略", body)
        if st != 200:
            raise BagFail(f"保存策略失败 {st}: {p}")
        return p

    def states(self) -> list[dict]:
        return self.get("/冻态")[1]

    def state(self, gid: str) -> dict:
        for r in self.states():
            if r["group_id"] == gid:
                return r
        raise BagFail(f"冻态缺组 {gid}")

    def groups(self) -> list[dict]:
        return self.get("/组")[1]

    def group(self, gid: str) -> dict:
        for g in self.groups():
            if g["id"] == gid:
                return g
        raise BagFail(f"组册缺组 {gid}")

    def tasks(self, gid: str | None = None) -> list[dict]:
        path = "/任务" + (f"?group_id={gid}" if gid else "")
        return self.get(path)[1]

    def events(self) -> list[dict]:
        return self.get("/事记")[1]

    def verify(self) -> dict:
        return self.get("/合缝")[1]

    def begin(self, gid: str, run_id: str, sid: str = "", reason: str = "验收袋开启确认条") -> dict:
        st, b = self.post(
            f"/组/{gid}/半截开启",
            {"session_id": sid or run_id, "run_id": run_id, "reason": reason},
        )
        if st != 200:
            raise BagFail(f"半截开启失败 {gid} run={run_id} status={st} body={b}")
        return b

    def hget(self, token: str, attempt: int | None = None):
        path = f"/半截/{token}" + (f"?attempt={attempt}" if attempt else "")
        return self.get(path)

    def disconnect(self, token: str, sid: str = "", delay_ms: int = 0):
        return self.post(f"/半截/{token}/断连", {"session_id": sid, "delay_ms": delay_ms})

    def commit(self, token: str, sid: str = ""):
        return self.post(f"/半截/{token}/提交", {"session_id": sid})

    def cancel(self, token: str):
        return self.post(f"/半截/{token}/取消", {})

    def seal_crack(self, token: str, attempt: int | None = None, kind: str = "void"):
        """对 cracked 卷续冻合缝(kind='commit')或回卷销缝(kind='void')，可钉 attempt。"""
        route = "续冻" if kind == "commit" else "销缝"
        return self.post(f"/半截/{token}/{route}",
                         {"attempt": attempt} if attempt is not None else {})

    def seal_all_cracks(self, gid: str, kind: str = "void") -> list[tuple]:
        """把某组所有 cracked 历史卷按指定方式收口（验袋清场/合缝演练用）。"""
        out = []
        for h in self.get("/半截")[1]:
            if h["group_id"] == gid and h["phase"] == "cracked":
                out.append((h["token"], h["attempt"], self.seal_crack(h["token"], h["attempt"], kind)))
        return out

    def heartbeat(self, token: str, sid: str = ""):
        return self.post(f"/半截/{token}/心跳", {"session_id": sid})

    def recover(self, sid: str = "bag-reconnect") -> dict:
        return self.post("/半截/恢复", {"session_id": sid})[1]

    def evidence(self) -> dict:
        return self.get("/半截/证据")[1]

    def thaw(self, gid: str):
        return self.post(f"/组/{gid}/解冻")

    def ensure_unfrozen(self, gid: str) -> None:
        s = self.state(gid)
        if int(s["frozen"]) == 1:
            self.thaw(gid)
            for _ in range(30):
                ts = self.tasks(gid)
                if ts and all(t["state"] == "运行" for t in ts):
                    return
                time.sleep(0.1)
        # 若残留 confirming 卷，恢复扫不掉（心跳新鲜时）；用取消/断连清场由各袋自行处理。

    def event_max_id(self) -> int:
        return max((e["id"] for e in self.events()), default=0)

    def events_after(self, after_id: int) -> list[dict]:
        return [e for e in self.events() if e["id"] > after_id]

    def max_half_id_for_group(self, gid: str) -> int:
        rows = self.get("/半截")[1]
        return max((h["id"] for h in rows if h["group_id"] == gid), default=0)


class Report:
    def __init__(self, name: str):
        self.name = name
        self.checks = 0
        self.failures: list[tuple[str, str]] = []

    def section(self, title: str) -> None:
        print(f"\n──── {title} ────")

    def check(self, cond: bool, label: str, detail: str = "") -> bool:
        self.checks += 1
        if cond:
            print(f"  PASS  {label}")
        else:
            self.failures.append((label, detail))
            print(f"  FAIL  {label}  | {detail}")
        return bool(cond)

    def finish(self) -> int:
        print(f"\n[{self.name}] 断言 {self.checks} 条，失败 {len(self.failures)} 条")
        for label, detail in self.failures:
            print(f"  ✗ {label} :: {detail}")
        print(f"RESULT: {'PASS' if not self.failures else 'FAIL'} — {self.name}")
        return 0 if not self.failures else 1


def tag() -> str:
    return time.strftime("%Y%m%d%H%M%S") + f"-p{os.getpid()}"


def evidence_dirs(c: Client) -> tuple[Path, Path]:
    cfg = c.config()
    void_dir = Path(os.environ.get("HALF_FRZ_VOID_DIR") or cfg["void_dir"])
    crack_dir = Path(os.environ.get("HALF_FRZ_CRACK_DIR") or cfg["crack_dir"])
    return void_dir, crack_dir


def find_run_evidence(directory: Path, token: str, attempt: int, run_id: str):
    """按 号#attempt + run_id 在某一口目录里找证据，返回 (path, payload)。"""
    d = Path(directory)
    if not d.exists():
        return None, None
    for p in sorted(d.glob(f"{token}-a{int(attempt):03d}-*.json")):
        try:
            payload = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if payload.get("run_id") == run_id:
            return p, payload
    return None, None


def wait_ttl(c: Client, extra: float = 1.5) -> float:
    ttl = float(c.config().get("heartbeat_ttl_seconds", 8))
    print(f"  …等待心跳超时 TTL={ttl}s（+{extra}s 余量）以模拟前端进程死亡后重连扫卷")
    time.sleep(ttl + extra)
    return ttl


def wait_phase(c: Client, token: str, attempt: int, phases, timeout: float = 12.0):
    deadline = time.monotonic() + timeout
    h = None
    while time.monotonic() < deadline:
        st, h = c.hget(token, attempt)
        if st == 200 and h and h["phase"] in phases:
            return h
        time.sleep(0.15)
    return h


def parse_args(argv, description: str):
    import argparse

    ap = argparse.ArgumentParser(description=description)
    ap.add_argument("--base-url", default=None, help="API 根地址，默认 $BASE_URL 或 http://127.0.0.1:14300")
    return ap.parse_args(argv)
