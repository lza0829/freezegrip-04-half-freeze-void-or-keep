#!/usr/bin/env python3
"""kill_frontend_mid_confirm.py 的前端会话进程替身。

它以独立进程代表「确认条未提交、会话仍活着」的前端会话：
  1. 用与 React 前端完全相同的协议开启 half-frz-jia 二次确认卷；
  2. 每 0.5s 发一次心跳，证明会话进程存活、确认条仍在；
  3. 被主夹具 SIGKILL 时当场死亡，发不出 pagehide 断连请求——
     后端只能靠心跳超时 + 重连恢复了结该卷。

仅用标准库；由 fixtures/kill_frontend_mid_confirm.py 以新进程组启动。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from urllib.parse import quote


def call(base: str, method: str, path: str, body=None):
    url = base.rstrip("/") + "/api" + quote(path, safe="/?=&")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=10) as r:
        txt = r.read().decode()
        return json.loads(txt) if txt else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", required=True)
    ap.add_argument("--gid", default="grp-alpha")
    ap.add_argument("--token", default="half-frz-jia")
    ap.add_argument("--sid", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--interval", type=float, default=0.5)
    args = ap.parse_args()

    h = call(
        args.api,
        "POST",
        f"/组/{args.gid}/半截开启",
        {"session_id": args.sid, "run_id": args.run_id, "reason": "夹具：确认条未提交会话"},
    )
    # READY 行是主夹具同步「确认条已弹出」的握手。
    print(f"READY {h['token']} {h['attempt']} {h['phase']}", flush=True)

    while True:
        try:
            call(args.api, "POST", f"/半截/{args.token}/心跳", {"session_id": args.sid})
        except Exception as e:  # 后端短暂抖动不退出，继续尝试直到被杀死
            print(f"heartbeat-error {e}", file=sys.stderr, flush=True)
        time.sleep(args.interval)


if __name__ == "__main__":
    raise SystemExit(main())
