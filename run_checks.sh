#!/usr/bin/env bash
# =============================================================================
# run_checks.sh — Freezegrip「半截冻 / half-frz」任务一键验收
#
# 顺序执行任务指定的全部验袋与杀进程夹具（共享同一个本地后端与两个证据口，
# 顺序按状态投影安全性排列：提交对照 -> 回未冻 -> 杀进程恢复 -> 邻组对照
# -> 留裂缝可见 -> 断连×提交竞争）：
#
#   1. commit_full_freeze.py            提交成功对照（整冻 + 挂起事记）
#   2. void_to_unfrozen.py               回未冻档（显式断连 + TTL 孤儿恢复）
#   3. fixtures/kill_frontend_mid_confirm.py  杀前端会话进程后重连只认态
#   4. peer_no_crack.py                  邻组乙在甲前后各抄，禁误半截
#   5. keep_crack_visible.py              留半截裂缝档（含口对调/孤儿 crack）
#   6. submit_while_nav_away.py          断连在途时另一线程提交的竞争压测
#
# 用法：
#   ./run_checks.sh                 # 复用已在 127.0.0.1:14300 的后端，否则自动拉起
#   ./run_checks.sh --reset         # 先清空 QA 库与两口 JSON 证据再跑（干净全量）
#   BASE_URL=http://127.0.0.1:14300 ./run_checks.sh
#
# 环境：后端需以 HALF_HEARTBEAT_TTL=2 HALF_TEST_HOOKS=1 运行（本脚本自动拉起时
# 会带上）；杀进程夹具会自管 9300 端口的 Vite（代理到 14300）。
# 退出码：0 = 全部脚本 RESULT: PASS；非 0 = 至少一个袋子失败。
# =============================================================================
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

PY="$ROOT/.venv/bin/python"
[ -x "$PY" ] || PY="$(command -v python3)"
BASE_URL="${BASE_URL:-http://127.0.0.1:14300}"
API_HOST="127.0.0.1"
API_PORT="14300"
export BASE_URL
export HALF_HEARTBEAT_TTL="${HALF_HEARTBEAT_TTL:-2}"
export HALF_TEST_HOOKS="${HALF_TEST_HOOKS:-1}"
export HALF_FRZ_VOID_DIR="${HALF_FRZ_VOID_DIR:-$ROOT/half_frz_void}"
export HALF_FRZ_CRACK_DIR="${HALF_FRZ_CRACK_DIR:-$ROOT/half_frz_crack}"

if [ "${1:-}" = "--reset" ]; then
  echo "== --reset：停掉占用 $API_PORT 的旧后端，清空 QA 库与两口 JSON 证据（保留 .gitkeep） =="
  kill_port_listener() {
    "$PY" - "$API_PORT" <<'PYEOF'
import os, signal, sys, time
port = int(sys.argv[1])
hexport = f"{port:04X}"
inodes = set()
for fn in ("/proc/net/tcp", "/proc/net/tcp6"):
    try:
        lines = open(fn, encoding="ascii").read().splitlines()[1:]
    except OSError:
        continue
    for line in lines:
        p = line.split()
        if len(p) < 10:
            continue
        if p[1].rsplit(":", 1)[1].upper() == hexport and p[3] == "0A":  # 0A=LISTEN
            inodes.add(p[9])
    if not inodes:
        sys.exit(0)
pids = set()
for name in os.listdir("/proc"):
    if not name.isdigit():
        continue
    fddir = f"/proc/{name}/fd"
    try:
        fds = os.listdir(fddir)
    except OSError:
        continue
    for fd in fds:
        try:
            link = os.readlink(f"{fddir}/{fd}")
        except OSError:
            continue
        if link.startswith("socket:[") and link[8:-1] in inodes:
            pids.add(int(name))
            break
for pid in pids:
    try:
        os.kill(pid, signal.SIGTERM)
        print(f"  停止旧后端 pid={pid}（端口 {port}）")
    except ProcessLookupError:
        pass
deadline = time.time() + 5
while time.time() < deadline and pids:
    if all(not os.path.exists(f"/proc/{p}") for p in pids):
        break
    time.sleep(0.2)
for pid in pids:
    if os.path.exists(f"/proc/{pid}"):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
PYEOF
  }
  kill_port_listener
  rm -f "$ROOT/data/freezegrip.db" "$ROOT/data/freezegrip.db-wal" "$ROOT/data/freezegrip.db-shm"
  find "$HALF_FRZ_VOID_DIR" "$HALF_FRZ_CRACK_DIR" -maxdepth 1 -name '*.json' -delete 2>/dev/null || true
fi

wait_api() {
  "$PY" - "$BASE_URL" <<'PYEOF'
import sys, time, urllib.request
from urllib.parse import quote
base = sys.argv[1].rstrip("/")
for _ in range(80):
    try:
        url = base + "/api" + quote("/健康", safe="/?=&")
        with urllib.request.urlopen(url, timeout=2) as r:
            if r.status == 200:
                sys.exit(0)
    except Exception:
        time.sleep(0.5)
sys.exit(1)
PYEOF
}

API_STARTED_BY_SCRIPT=0
if wait_api; then
  echo "== 后端已在 $BASE_URL 可达，复用现有进程 =="
else
  echo "== 后端不可达，使用 $PY 自动拉起 uvicorn（TTL=$HALF_HEARTBEAT_TTL hooks=$HALF_TEST_HOOKS） =="
  mkdir -p "$ROOT/data"
  # 后台子 shell 内 export 后 exec：$! 即 uvicorn 进程 PID，写入 pid 文件便于排查；
  # nohup + 重定向保证本脚本退出后服务继续存活。
  (
    cd "$ROOT/backend"
    export FREEZEGRIP_DB="$ROOT/data/freezegrip.db"
    export HALF_FRZ_VOID_DIR="$HALF_FRZ_VOID_DIR"
    export HALF_FRZ_CRACK_DIR="$HALF_FRZ_CRACK_DIR"
    export HALF_HEARTBEAT_TTL="$HALF_HEARTBEAT_TTL"
    export HALF_TEST_HOOKS="$HALF_TEST_HOOKS"
    exec nohup "$PY" -m uvicorn app.main:app --host "$API_HOST" --port "$API_PORT" \
      > "$ROOT/data/qa_api.log" 2>&1
  ) &
  API_PID=$!
  echo "$API_PID" > "$ROOT/data/qa_api.pid"
  API_STARTED_BY_SCRIPT=1
  if ! wait_api; then
    echo "!! 后端启动失败，见 $ROOT/data/qa_api.log"
    tail -40 "$ROOT/data/qa_api.log" 2>/dev/null || true
    exit 2
  fi
  echo "== 后端已拉起（pid $API_PID，日志 data/qa_api.log） =="
fi

# 前端依赖（杀进程夹具需要 Vite）：若 node_modules 缺失则尝试安装。
if [ ! -x "$ROOT/frontend/node_modules/.bin/vite" ]; then
  echo "== 前端 node_modules 缺失，尝试 npm install（缓存 /tmp/npm-cache-node） =="
  ( cd "$ROOT/frontend" && npm install --no-audit --no-fund --cache /tmp/npm-cache-node ) \
    || echo "!! npm install 失败；kill_frontend_mid_confirm 夹具可能无法自管 Vite"
  [ -x "$ROOT/frontend/node_modules/.bin/esbuild" ] && \
    ( cd "$ROOT/frontend" && node node_modules/esbuild/install.js ) 2>/dev/null || true
fi

declare -a SCRIPTS=(
  "commit_full_freeze.py|提交成功对照 commit_full_freeze"
  "void_to_unfrozen.py|回未冻档 void_to_unfrozen"
  "fixtures/kill_frontend_mid_confirm.py|杀前端会话进程 kill_frontend_mid_confirm"
  "peer_no_crack.py|邻组对照 peer_no_crack"
  "keep_crack_visible.py|留裂缝档 keep_crack_visible"
  "submit_while_nav_away.py|竞争压测 submit_while_nav_away"
)

PASS=0
FAIL=0
declare -a FAILED_NAMES=()

for entry in "${SCRIPTS[@]}"; do
  rel="${entry%%|*}"
  name="${entry##*|}"
  echo
  echo "######################################################################"
  echo "# RUN $name  ($rel)"
  echo "######################################################################"
  if [ "$rel" = "fixtures/kill_frontend_mid_confirm.py" ]; then
    "$PY" "$ROOT/$rel" --api "$BASE_URL"
  else
    "$PY" "$ROOT/$rel" --base-url "$BASE_URL"
  fi
  rc=$?
  if [ "$rc" -eq 0 ]; then
    echo ">>> PASS: $name"
    PASS=$((PASS + 1))
  else
    echo ">>> FAIL($rc): $name"
    FAIL=$((FAIL + 1))
    FAILED_NAMES+=("$name")
  fi
done

echo
echo "======================================================================"
echo "验收汇总：PASS=$PASS FAIL=$FAIL（共 ${#SCRIPTS[@]} 个脚本）"
if [ "$FAIL" -gt 0 ]; then
  printf '  失败：%s\n' "${FAILED_NAMES[@]}"
  echo "后端日志：$ROOT/data/qa_api.log；Vite 日志：$ROOT/data/kill_vite.log"
  exit 1
fi
echo "全部验袋与夹具 RESULT: PASS。证据实物：$HALF_FRZ_VOID_DIR 与 $HALF_FRZ_CRACK_DIR"
exit 0
