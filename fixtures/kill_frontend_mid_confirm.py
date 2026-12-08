#!/usr/bin/env python3
"""fixtures/kill_frontend_mid_confirm.py

任务规定的杀进程夹具：确认条未提交时，杀掉前端会话进程再开，
验收只认重连后态，禁半截成功事记。

本夹具在本机以可重复的进程边界重演该场景（无浏览器依赖，仅标准库）：
  1. 听法钉置「半截挂起回卷」开启（本夹具验收回未冻档），甲组清到未冻；
  2. 拉起前端 Vite 进程（frontend/node_modules/.bin/vite，端口 9300）；
  3. 启动 _mid_confirm_worker.py 作为「前端会话进程」：它开 half-frz-jia
     二次确认卷并持续心跳，确认条保持未提交；
  4. 握手 READY 后，SIGKILL 会话进程（发不出断连），并 SIGKILL 旧 Vite；
  5. 重新拉起 Vite（「再开」），校验首页与 /api 代理可用；
  6. 等心跳 TTL 过期，以新会话身份调用 /api/半截/恢复（=重连后前端首动作）；
  7. 只认重连后态：half-frz-jia#aN 必须 voided、冻态钉干净未冻、任务全运行、
     无挂起成功事记、half_frz_void/ 有 heartbeat_timeout 证据、crack 口无此 run。

用法：
  python3 fixtures/kill_frontend_mid_confirm.py [--api URL] [--web-port 9300] [--keep-web]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

FIX_DIR = Path(__file__).resolve().parent
ROOT = FIX_DIR.parent
sys.path.insert(0, str(ROOT))

from qa_baglib import Client, Report, evidence_dirs, find_run_evidence, tag  # noqa: E402

GID, TOKEN = "grp-alpha", "half-frz-jia"


def http_get(url: str, timeout: float = 5):
    # 中文路径（如 /api/健康）必须 percent-encode，否则 urllib 直接抛 UnicodeEncodeError。
    try:
        parts = urlsplit(url)
        enc = urlunsplit((
            parts.scheme, parts.netloc,
            quote(parts.path, safe="/%"), parts.query, parts.fragment,
        ))
        with urllib.request.urlopen(enc, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except Exception as e:
        return 0, str(e)


def port_open(host: str, port: int) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.5)
    try:
        return s.connect_ex((host, port)) == 0
    finally:
        s.close()


def wait_web(url: str, need: str | None = None, tries: int = 60) -> bool:
    for _ in range(tries):
        st, txt = http_get(url)
        if st == 200 and (need is None or need in txt):
            return True
        time.sleep(0.5)
    return False


def kill_group(proc: subprocess.Popen, sig: int = signal.SIGKILL) -> None:
    try:
        pgid = os.getpgid(proc.pid)
        os.killpg(pgid, sig)
    except (ProcessLookupError, PermissionError):
        try:
            proc.kill()
        except Exception:
            pass
    try:
        proc.wait(timeout=5)
    except Exception:
        pass


def spawn_vite(port: int, r: Report):
    vite = ROOT / "frontend" / "node_modules" / ".bin" / "vite"
    if not vite.exists():
        npm = shutil.which("npm")
        if not npm:
            r.check(False, "找不到 vite 且无 npm，无法拉起前端进程", str(vite))
            return None
        cmd = [npm, "run", "dev", "--", "--host", "127.0.0.1", "--port", str(port), "--strictPort"]
    else:
        cmd = [str(vite), "--host", "127.0.0.1", "--port", str(port), "--strictPort"]
    env = dict(os.environ)
    env["npm_config_cache"] = "/tmp/npm-cache-node"
    env["NPM_CONFIG_CACHE"] = "/tmp/npm-cache-node"
    log = open(ROOT / "data" / "kill_vite.log", "ab") if (ROOT / "data").exists() else subprocess.DEVNULL
    proc = subprocess.Popen(
        cmd, cwd=str(ROOT / "frontend"), env=env, stdout=log, stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    return proc


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="kill_frontend_mid_confirm 杀进程夹具")
    ap.add_argument("--api", default=os.environ.get("BASE_URL") or os.environ.get("API_URL") or "http://127.0.0.1:14300")
    ap.add_argument("--web-host", default="127.0.0.1")
    ap.add_argument("--web-port", type=int, default=int(os.environ.get("WEB_PORT", "9300")))
    ap.add_argument("--keep-web", action="store_true", help="结束后保留 Vite 进程")
    args = ap.parse_args(argv)

    c = Client(args.api)
    r = Report("fixtures/kill_frontend_mid_confirm")
    if not c.wait_health():
        print(f"API 不可达: {c.base}；请先启动后端（./run_checks.sh 会自动拉起）")
        return 2

    web_base = f"http://{args.web_host}:{args.web_port}"
    run_id = f"kill-mid-confirm-{tag()}"
    sid_old = f"kill-session-old-{tag()}"
    sid_new = f"kill-session-reopen-{tag()}"

    r.section("准备：回卷档 + 甲组未冻 + 恢复孤儿 + 事记基线")
    c.set_policy(True)
    c.ensure_unfrozen(GID)
    c.recover("kill-fixture-setup")
    baseline = c.event_max_id()
    r.check(True, f"事记基线 id={baseline}；run_id={run_id}")

    # ---- 前端进程：优先自管 Vite；端口已被外部前端占用则挂接核验 ----
    external_web = port_open(args.web_host, args.web_port)
    vite_proc = None
    if external_web:
        st, html = http_get(web_base + "/")
        r.check(st == 200 and 'id="root"' in html, "端口已有前端在跑，挂接为「再开」后的前端", f"status={st}")
        print("  注意：9300 已有外部前端进程，本夹具不杀它；会话进程仍按要求 SIGKILL。")
    else:
        r.section("拉起前端 Vite 进程（确认条载体）")
        (ROOT / "data").mkdir(exist_ok=True)
        vite_proc = spawn_vite(args.web_port, r)
        if vite_proc is not None:
            ok = wait_web(web_base + "/", need='id="root"')
            r.check(ok, "Vite 首次启动并返回 index.html（含 #root）")
            st, proxy_txt = http_get(web_base + "/api/健康")
            r.check(st == 200 and "正常" in proxy_txt, "Vite /api 代理到后端可用", f"status={st} body={proxy_txt[:80]}")

    # ---- 启动前端会话进程替身（开确认卷 + 心跳） ----
    r.section("启动前端会话进程：开启 half-frz-jia 确认条并持续心跳")
    worker_log = open("/tmp/kill_mid_confirm_worker.log", "wb")
    worker = subprocess.Popen(
        [sys.executable, str(FIX_DIR / "_mid_confirm_worker.py"),
         "--api", c.base, "--gid", GID, "--token", TOKEN,
         "--sid", sid_old, "--run-id", run_id],
        stdout=subprocess.PIPE, stderr=worker_log, start_new_session=True,
    )
    ready = ""
    deadline = time.monotonic() + 20
    import select
    while time.monotonic() < deadline:
        if worker.poll() is not None:
            break
        rd, _, _ = select.select([worker.stdout], [], [], 1.0)
        if rd:
            line = worker.stdout.readline().decode("utf-8", "replace").strip()
            if line.startswith("READY"):
                ready = line
                break
    r.check(bool(ready), "会话进程握手 READY（确认条已弹出、未提交）", ready or "worker 未就绪，见 /tmp/kill_mid_confirm_worker.log")
    parts = ready.split()
    attempt = int(parts[2]) if len(parts) >= 3 else None
    if attempt is None:
        kill_group(worker)
        if vite_proc and not args.keep_web:
            kill_group(vite_proc)
        return r.finish()
    r.check(parts[1] == TOKEN and parts[3] == "confirming", "READY 钉住 half-frz-jia/confirming", ready)

    # 让心跳至少发一轮
    time.sleep(1.2)
    st, hb = c.hget(TOKEN, attempt)
    r.check(st == 200 and hb["phase"] == "confirming" and hb["run_id"] == run_id,
            "杀进程前后端卷处于 confirming 且心跳在续", f"{hb.get('phase')} beat={hb.get('last_beat')}")

    # ---- 杀：前端会话进程 SIGKILL（无断连），并杀旧 Vite ----
    r.section("确认条未提交：SIGKILL 前端会话进程 + 旧前端进程")
    kill_group(worker, signal.SIGKILL)
    try:
        rc = worker.wait(timeout=5)
    except Exception:
        rc = None
    r.check(rc is not None and rc < 0, "会话进程被 SIGKILL 当场杀死（发不出断连请求）", f"returncode={rc}")

    if vite_proc is not None:
        kill_group(vite_proc, signal.SIGKILL)
        r.check(True, "旧 Vite 前端进程已杀")
        r.section("再开：重新拉起前端进程")
        vite_proc = spawn_vite(args.web_port, r)
        ok = bool(vite_proc) and wait_web(web_base + "/", need='id="root"')
        r.check(ok, "新 Vite 启动并返回页面（前端已再开）")
        st, proxy_txt = http_get(web_base + "/api/健康")
        r.check(st == 200 and "正常" in proxy_txt, "再开后前端 /api 代理仍通", f"status={st}")

    # ---- 重连恢复：等心跳 TTL 过期，新会话首动作调 /半截/恢复 ----
    r.section("重连：等待心跳 TTL 后以新会话调用恢复（验收只认此后态）")
    ttl = float(c.config().get("heartbeat_ttl_seconds", 8))
    print(f"  …等待 TTL={ttl}s+1.5s 让被杀会话心跳过期")
    time.sleep(ttl + 1.5)
    rec = c.recover(sid_new)
    hit = [x for x in rec.get("recovered", []) if x.get("run_id") == run_id]
    r.check(len(hit) == 1 and hit[0]["phase"] == "voided", "重连恢复把被杀会话的半卷按回卷档了结为 voided",
            f"count={rec.get('count')} hits={[(x.get('run_id'), x.get('phase')) for x in rec.get('recovered', [])]}")

    # ---- 验收：只认重连后态 ----
    r.section("验收：重连后态五面并核 + 两口落点")
    st, h = c.hget(TOKEN, attempt)
    r.check(st == 200 and h["phase"] == "voided", "half-frz-jia 号可核且终态 voided", f"status={st} {h}")
    pin = c.state(GID)
    r.check(int(pin["frozen"]) == 0 and pin.get("pin_state") == "未冻",
            "甲组重连后干净未冻（无半截裂缝）", f"frozen={pin['frozen']} pin={pin.get('pin_state')}")
    tasks = c.tasks(GID)
    r.check(all(t["state"] == "运行" for t in tasks), "任务表甲全部运行", f"{[(t['id'], t['state']) for t in tasks]}")
    after = [e for e in c.events() if e["id"] > baseline]
    success = [e for e in after if e["kind"] == "挂起" or ("已冻结" in e["detail"] and GID in e["detail"])]
    r.check(not success, "全程无甲挂起成功事记（禁半截成功事记）",
            f"{[(e['id'], e['kind'], e['detail'][:60]) for e in success]}")

    void_dir, crack_dir = evidence_dirs(c)
    vp, payload = find_run_evidence(void_dir, TOKEN, attempt, run_id)
    r.check(vp is not None and payload is not None, f"half_frz_void/ 接到恢复：{vp}", f"void_dir={void_dir}")
    if payload:
        r.check(payload["disposition"] == "rolled_back_unfrozen", "证据 disposition=rolled_back_unfrozen",
                payload.get("disposition"))
        r.check("heartbeat_timeout" in payload.get("reason", ""),
                "证据原因=心跳超时孤儿恢复（进程被杀路径）", payload.get("reason"))
        r.check(payload["state_after"]["pin_state"] == "未冻", "证据快照为干净未冻")
    cp, _ = find_run_evidence(crack_dir, TOKEN, attempt, run_id)
    r.check(cp is None, "杀进程未产生 crack 档证据（本夹具走回卷档）", str(cp))

    # ---- 清理 ----
    try:
        worker_log.close()
    except Exception:
        pass
    if vite_proc is not None and not args.keep_web:
        kill_group(vite_proc, signal.SIGTERM)
        print("  已清理自管 Vite（--keep-web 可保留）")
    print(f"\n  夹具证据: {vp}")
    return r.finish()


if __name__ == "__main__":
    raise SystemExit(main())
