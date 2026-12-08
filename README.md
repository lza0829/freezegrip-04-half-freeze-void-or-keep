# 冻组 Freezegrip · 半截冻（half-frz）二次确认与断会话恢复

进程组挂起 / 解冻控制台（系统与底层 · 操作系统/内核）。在既有「整组挂起 / 解冻」
能力之上，新增**挂起手二次确认条未提交即断会话**的完整处置链：

- 挂起手对甲 `grp-alpha` 弹出二次确认，半截号稳定为 **`half-frz-jia`**；
  对乙 `grp-beta` 同构弹确认时号**对调为 `half-frz-yi`**，行级隔离、禁误半截。
- 人不点提交、直接断开会话/导航（或前端进程被 SIGKILL）后，同一次半截尝试只能
  按**开启确认条时快照的听法档位**落到且仅落到一个结局，两档不串：
  - **回未冻档**（策略 `half_freeze_rollback=1`）：整组退回未冻，证据落
    [`half_frz_void/`](half_frz_void/)，重连后冻态钉干净「未冻」、任务全运行、
    **无挂起成功事记**；
  - **留半截档**（`half_freeze_rollback=0`）：留下可核的半截冻裂缝，证据落
    [`half_frz_crack/`](half_frz_crack/)，冻态钉三态读作「**半截冻**」而不得读成
    干净未冻，任务表仍全部运行（正式冻结从未提交），`/api/合缝` 全量登记裂缝并
    给出含 half-frz 号与「未提交/未完成挂起」的解释，重连后可在半截冻窗口
    **续冻合缝**或**回卷销缝**。
- 解冻侧的超时确认席使用独立控件命名（`thaw-confirm-*` / `thaw-timeout-*`），
  与挂起手的 `half-frz-*` 控件**无共用 testid**（有静态审计）。

> 两个证据口目录在交付时只含 `.gitkeep`；所有证据 JSON 由验收/运行生成
> （`*.json` 已在 `.gitignore`）。

## 页面与入口

| 路由 | 页面 | 关键内容 |
| --- | --- | --- |
| `/` | 组册 Groups | 每组冻态钉三态 + 最新半截号 |
| `/freeze` | 挂起手 FreezeAction | 发起挂起 → `half-frz-*` 二次确认条、心跳、断连导航、确认条旁「半截冻窗口」入口 |
| `/half?token=half-frz-jia` | 半截冻窗口 HalfRollback | 卷表（号#attempt 可核）、重连恢复、逐卷续冻/销缝、两口证据清单 |
| `/freeze-state` | 冻态钉 FreezeState | 冻结 / 半截冻 / 未冻三态 + 裂缝提示与跳转 |
| `/verify` | 冻组合缝 Verify | `seam` ∈ 合缝 / 裂缝在档 / 撕裂、硬问题、裂缝解释卡 |
| `/thaw` | 解冻 ThawAction | 独立二次确认 + 20s 超时走开另一口（`thaw-timeout-*`） |
| `/policy` | 听法策略 | `half_freeze_rollback` 两档开关（确认条开启时快照） |
| `/events` | 事记 | `半截确认 / 半截回卷 / 半截裂缝 / 半截提交 / 半截合缝 / 挂起 / 解冻` |

前端：http://127.0.0.1:9300 ；API：http://127.0.0.1:14300（Vite `/api` 代理到 14300）。

## 状态机与一致性

每条半截卷 `half_freeze` 以 `(token, attempt)` 唯一标识，状态迁移：

```
                 提交(条件认领)                续冻合缝 seal_commit
   confirming ───────────────▶ committed ◀──────────────┐
      │  │  │                                              │
      │  │  └─ 断连/超时恢复(按快照 track) ──▶ cracked ─────┘
      │  │                                     │  │
      │  │                                     │  └─ 回卷销缝 seal_void ──▶ voided
      │  └─ 确认条显式取消(强制 void) ───────▶ voided
      └─ (begin 复用同组 confirming 卷，不重复开卷)
```

- **档位快照**：`begin` 时读策略并把 `track` 写入该卷；之后切换听法不影响在途卷，
  保证「回未冻与留半截不能串」。
- **并发安全**：每 token 进程内 `threading.Lock` + SQLite 条件
  `UPDATE ... WHERE phase='confirming'`（rowcount 判定）+ `PRAGMA busy_timeout`；
  断连在服务端临界区内可经测试钩子停留 `delay_ms`，确定性制造「断连请求未返回时
  另一线程点提交」的重叠。输方提交得 409 或看到终态，绝不与口档对打。
- **冻态钉投影**：`冻结`（`freeze_state.frozen=1` 优先）/ `半截冻`（该组**最新一集**
  半截卷为 cracked）/ `未冻`。半截卷是按次追加的剧集日志（`half-frz-jia#a001/a002…`），
  更早未销缝的裂缝不盖过最新姿态，但仍由 `/合缝` 的 `half_cracks` **全量登记**、
  逐条解释，不会丢、不会被读成干净未冻。
- **证据快照时序**：状态 UPDATE 先落库，再拍摄 `state_after`（钉态/任务表）写入证据，
  保证证据实物与了结后态一致。
- **孤儿恢复**：心跳 TTL（默认 8s，QA 设 2s）过期或带 `disconnected_at` 的 confirming
  卷，由 `POST /api/半截/恢复`（前端进入挂起手/半截窗口及重连后首动作）按各自快照
  档位了结并写对应口；杀进程夹具验证的正是这条无断连路径。

## HTTP API（前缀 `/api`，中文路径已按 UTF-8 处理）

半截域（`backend/app/routers/half.py`）：

| 方法路径 | 说明 |
| --- | --- |
| `GET  /半截/配置` | TTL、钩子开关、两口目录、号映射 |
| `POST /半截/恢复` | 扫断连/心跳超时孤儿并按快照了结 `{session_id}` |
| `GET  /半截` | 全部半截卷（新→旧） |
| `GET  /半截/证据` | 扫描两口 JSON 证据 |
| `POST /组/{gid}/半截开启` | 开确认条/复用 confirming，body `{session_id,run_id,reason}` |
| `GET  /半截/{token}?attempt=N` | 取指定卷（缺省最新） |
| `POST /半截/{token}/心跳` | 续心跳 `{session_id}` |
| `POST /半截/{token}/断连` | 断会话导航；`{session_id,delay_ms}`（delay 仅 `HALF_TEST_HOOKS=1` 生效） |
| `POST /半截/{token}/提交` | 确认提交：条件认领并同事务整组冻结 |
| `POST /半截/{token}/取消` | 确认条显式取消，强制 void 口 |
| `POST /半截/{token}/续冻` | cracked 卷续提合缝 `{attempt?}` → 整冻 |
| `POST /半截/{token}/销缝` | cracked 卷回卷销缝 `{attempt?}` → void 口补证 |

既有接口：`GET /健康`、`GET/PUT /策略`、`GET /组`、`GET /冻态`、`GET /任务`、
`GET /事记`、`GET /合缝`、`POST /组/{id}/挂起|解冻|信号|在途写` 等。

证据 schema：`freezegrip/half-frz-evidence/1`，文件名
`{token}-a{attempt:03d}-{run-slug}.json`（碰撞加随机后缀），含
`token/group_id/attempt/half_ref/run_id/track/disposition/reason/state_after/
seam_explanation`。`disposition` 取值：`rolled_back_unfrozen`、`crack_visible`、
`manual_cancel_void`、`crack_sealed_to_void`。

## 本地运行（无 Docker）

```bash
# 1) 后端（Python 3.11，依赖见 backend/requirements.txt；仓库自带 .venv 可直接用）
cd /workspace/backend
FREEZEGRIP_DB=/workspace/data/freezegrip.db \
HALF_FRZ_VOID_DIR=/workspace/half_frz_void \
HALF_FRZ_CRACK_DIR=/workspace/half_frz_crack \
HALF_HEARTBEAT_TTL=8 \
/workspace/.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 14300

# 2) 前端（另一个终端；依赖已装于 frontend/node_modules）
cd /workspace/frontend
node_modules/.bin/vite --host 127.0.0.1 --port 9300 --strictPort
# 若 npm 缓存目录不可写：npm install --no-audit --no-fund --cache /tmp/npm-cache-node
```

打开 http://127.0.0.1:9300 。首次启动后端会自动建表并播种甲乙两组（各 2 个任务）
与默认策略。生产/容器方式：`docker compose up -d --build`（api:14300、web:9300→80，
`./data`、`./half_frz_void`、`./half_frz_crack` 已挂载）。

## 一键验收

```bash
./run_checks.sh            # 后端已在 14300 则复用，否则自动用 .venv 拉起
./run_checks.sh --reset    # 先停掉 14300 旧后端、清空 QA 库与两口 JSON，再全量跑
```

`run_checks.sh` 按状态安全顺序执行任务指定的六个脚本（全部仅用 Python 标准库，
共享 `qa_baglib.py` HTTP 夹具库）：

| 顺序 | 脚本 | 断言数（最近干净全量） | 验收内容 |
| --- | --- | --- | --- |
| 1 | `commit_full_freeze.py` | 19 | 提交成功对照：committed→冻结/任务全冻/唯一含 half_ref 挂起事记/两口无证据；重复提交 409；提交后断连幂等不回滚；解冻复位 |
| 2 | `void_to_unfrozen.py` | 50 | 回未冻档两条路径（显式断连、TTL 孤儿恢复）五面并核 + 证据落点 + **控件名隔离静态审计** |
| 3 | `fixtures/kill_frontend_mid_confirm.py` | 20 | 自管 Vite(9300) 与 `_mid_confirm_worker.py` 会话进程；READY 握手后 **SIGKILL 会话进程与旧 Vite**、再开 Vite、TTL+重连恢复；只认重连后态（voided/未冻/任务运行/无成功事记/`heartbeat_timeout` 证据/crack 口无此 run） |
| 4 | `peer_no_crack.py` | 49 | 乙在甲前后各抄：行级 max-id 隔离、号对调、旧卷证据文件不被后续改动、甲 void 不串乙裂缝、三口…两口全量 token↔group 绑定审计 |
| 5 | `keep_crack_visible.py` | 62 | 留半截档：甲显式 crack、乙口对调 crack、甲 TTL 孤儿 crack；钉态/组册/任务/合缝解释/notes/证据快照全核，刻意不销缝 |
| 6 | `submit_while_nav_away.py` | 140–154（随赢家分支浮动） | 两档各跑 H（服务端 hold 钩子，断连确定性赢）、S（提交先行）、8 轮 Barrier 纯并发 R；逐轮核响应↔终态严格对应、409、钉态、任务、事记、唯一口证据、无 5xx/锁错误；要求两种赢家与两档断连赢家都出现 |

五个确定性袋子断言数固定为 19 / 50 / 20 / 49 / 62；竞争袋每个断连赢家分支比提交分支多 2 条
断言，故总数随调度浮动（三次干净运行分别为 142 / 140 / 154，均 0 失败）。

最近一次 `./run_checks.sh --reset`（2026-12-08，脚本自动停旧服→清库清口→拉起
最终代码服务器）结果：**6/6 脚本 RESULT: PASS，该轮合计 354 条断言 0 失败**
（19+50+20+49+62+154）；竞争 20 轮分布为提交赢 5、断连赢 void 7、断连赢 crack 8，
H 轮两档均断连赢（提交 409）、S 轮均提交赢，R 轮混赢且逐轮状态自洽。
该轮两口实物证据：`half_frz_void/` 11 份、`half_frz_crack/` 14 份，
文件名与各轮 `token-aNNN-run_id` 一一对应。

附加的续办收口往返验证（独立临时库/端口，验证续冻/销缝 attempt 定位）：

```bash
mkdir -p /tmp/seal_qa/void /tmp/seal_qa/crack
cd /workspace/backend
FREEZEGRIP_DB=/tmp/seal_qa/qa.db \
HALF_FRZ_VOID_DIR=/tmp/seal_qa/void HALF_FRZ_CRACK_DIR=/tmp/seal_qa/crack \
HALF_HEARTBEAT_TTL=2 HALF_TEST_HOOKS=1 \
/workspace/.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 14301 &
cd /workspace && /workspace/.venv/bin/python qa_seal_roundtrip.py --base-url http://127.0.0.1:14301
# 最近结果：28/28 PASS（销缝补证 disposition、续冻整冻事记、旧 attempt 不波及新卷、409/404、空 body 兼容、终态合缝）
```

也可单独运行任一袋子：`/workspace/.venv/bin/python void_to_unfrozen.py [--base-url URL]`
（涉及 TTL 等待的袋子在 `HALF_HEARTBEAT_TTL=2` 的服务器上约 4s/路径）。

## 环境变量

| 变量 | 默认 | 作用 |
| --- | --- | --- |
| `FREEZEGRIP_DB` | `data/freezegrip.db`（相对 `backend/` 启动目录） | SQLite 路径 |
| `HALF_FRZ_VOID_DIR` | `<repo>/half_frz_void` | 回未冻/销缝证据口 |
| `HALF_FRZ_CRACK_DIR` | `<repo>/half_frz_crack` | 留裂缝证据口 |
| `HALF_HEARTBEAT_TTL` | `8` | 心跳超时秒数；QA 用 `2` |
| `HALF_TEST_HOOKS` | `0` | `1` 时断连接受 `delay_ms` 临界区停留（竞争袋 H 轮依赖） |

## 主要改动文件

- 后端：`backend/app/config.py`（两口/TTL/钩子/号映射）、`backend/app/db.py`
  （`half_freeze` 表与索引、busy_timeout、迁移）、`backend/app/services/half_freeze.py`
  （状态机/锁/恢复/提交/续冻销缝/证据）、`backend/app/services/freeze.py`
  （三态钉投影、`/合缝` 裂缝登记）、`backend/app/routers/half.py`、`main.py` 挂路由、
  `routers/api.py` 冻态 enrich。
- 前端：`src/api.js`、`src/pages/FreezeAction.jsx`（确认条/心跳/pagehide keepalive
  断连/重连恢复）、`HalfRollback.jsx`（窗口/逐卷续办/两口）、`FreezeState.jsx`、
  `Groups.jsx`、`Verify.jsx`、`ThawAction.jsx`（独立超时口）、`styles.css`。
- 验收：`qa_baglib.py`、五个根目录验袋 + `fixtures/` 杀进程夹具、`qa_seal_roundtrip.py`、
  `run_checks.sh`、`docker-compose.yml`、`.gitignore`。
