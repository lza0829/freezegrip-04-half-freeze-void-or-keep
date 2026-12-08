#!/usr/bin/env python3
"""验袋 void_to_unfrozen.py —— 回未冻档（half_frz_void）。

场景：挂起手对甲（grp-alpha）弹出二次确认 half-frz-jia，人不点提交，
直接断开会话/导航。验收只认重连后态：
  1. 听法「半截挂起回卷」开启；
  2. 显式断连一次、心跳超时恢复扫孤儿一次，两条路径都必须整组退回未冻；
  3. 重连后冻态钉是干净「未冻」（不得带半截裂缝），任务表全部运行；
  4. 事记卷在场景窗口内不得出现 grp-alpha 的挂起成功事记（禁半截成功事记）；
  5. half_frz_void/ 有可核证据，half_frz_crack/ 不得混入同一 run；
  6. 挂起手/半截回卷/冻态钉/任务表/冻组合缝五面并核；
  7. 前端控件名审计：half-frz-* 与超时解冻口 thaw-timeout-* 禁共用控件名。

退出码 0 = 全部断言通过。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from qa_baglib import (  # noqa: E402
    Client, Report, ROOT, evidence_dirs, find_run_evidence, parse_args, tag, wait_ttl,
)

GID = "grp-alpha"
TOKEN = "half-frz-jia"


def audit_control_names(r: Report) -> None:
    r.section("前端控件名隔离审计（half-frz-* vs thaw-confirm/thaw-timeout-*）")
    src = ROOT / "frontend" / "src"
    if not src.exists():
        r.check(True, "前端源码目录不存在，跳过静态控件名审计")
        return
    freeze_page = (src / "pages" / "FreezeAction.jsx").read_text(encoding="utf-8")
    thaw_page = (src / "pages" / "ThawAction.jsx").read_text(encoding="utf-8")

    # 1) 解冻确认席/超时另一口必须使用独立控件名。
    for name in [
        'data-testid="thaw-confirm-bar"',
        'data-testid="thaw-confirm-submit"',
        'data-testid="thaw-confirm-cancel"',
        'data-testid="thaw-confirm-countdown"',
        'data-testid="thaw-timeout-notice"',
        'data-testid="thaw-timeout-alt-exit"',
    ]:
        r.check(name in thaw_page, f"解冻口控件存在且独立命名: {name}")

    # 2) 挂起手半截确认必须钉住 half-frz-jia / half-frz-yi 与 half-frz-* 动态控件。
    r.check("half-frz-jia" in freeze_page and "half-frz-yi" in freeze_page,
            "挂起手页含甲/乙半截冻号映射")
    for frag in [
        "${half.token}-confirm-bar",
        "${half.token}-confirm-submit",
        "${half.token}-confirm-cancel",
        "${half.token}-half-window-entry",
        "${half.token}-disconnect-nav",
    ]:
        r.check(frag in freeze_page, f"半截确认控件使用 half-frz-* 前缀: {frag}")

    # 3) 静态 data-testid 字面量在两个页面间不得有任何交集（禁共用控件名）。
    import re

    def literals(text: str) -> set[str]:
        return set(re.findall(r'data-testid="([^"$][^"]*)"', text))

    fz, th = literals(freeze_page), literals(thaw_page)
    shared = fz & th
    r.check(not shared, "挂起确认与超时解冻口无共用静态控件名", f"shared={sorted(shared)}")

    # 4) 全前端不得出现把两类语义混在同一个 testid 里的命名。
    all_tests = set()
    for p in src.rglob("*.jsx"):
        all_tests |= literals(p.read_text(encoding="utf-8"))
    bad = [t for t in all_tests if ("half-frz" in t and "thaw" in t)]
    r.check(not bad, "不存在 half-frz 与 thaw 混合的控件名", f"bad={bad}")


def assert_void_post_state(c: Client, r: Report, run_id: str, attempt: int, label: str) -> None:
    r.section(f"重连后五面并核（{label} run={run_id} a{attempt:03d}）")
    st, h = c.hget(TOKEN, attempt)
    r.check(st == 200 and h["phase"] == "voided", f"半截卷终态=voided", f"status={st} h={h}")
    r.check(h["run_id"] == run_id, "半截卷 run_id 可核", f"h.run_id={h.get('run_id')}")

    pin = c.state(GID)
    r.check(int(pin["frozen"]) == 0, "冻态钉原始 frozen 位=0（未正式冻结）", str(pin))
    r.check(pin.get("pin_state") == "未冻", "冻态钉三态读作干净「未冻」（不得读成半截冻）",
            f"pin_state={pin.get('pin_state')}")
    r.check(pin.get("half") and pin["half"]["phase"] == "voided" and pin["half"]["run_id"] == run_id,
            "冻态钉挂接的正是本次已回卷半截卷", str(pin.get("half")))

    g = c.group(GID)
    r.check(g.get("pin_state") == "未冻", "组册冻态同为「未冻」", f"pin_state={g.get('pin_state')}")

    tasks = c.tasks(GID)
    states = {t["state"] for t in tasks}
    r.check(len(tasks) == 2 and states == {"运行"}, "任务表甲两任务全部运行", f"states={states}")

    v = c.verify()
    hard_alpha = [i for i in v.get("issues", []) if GID in i]
    r.check(v.get("ok") is True and not hard_alpha, "冻组合缝无甲硬撕裂",
            f"ok={v.get('ok')} issues={v.get('issues')}")
    crack_runs = {x.get("run_id") for x in v.get("half_cracks", [])}
    r.check(run_id not in crack_runs, "本次 void 卷不出现在裂缝档解释中", f"crack_runs={crack_runs}")

    after = c.events_after(BASELINE_ID)
    success = [e for e in after if e["kind"] == "挂起" or "已冻结" in e["detail"]]
    r.check(not success, "场景窗口无挂起成功事记（禁半截成功事记）",
            f"events={[(e['id'], e['kind'], e['detail']) for e in success]}")

    void_dir, crack_dir = evidence_dirs(c)
    vp, payload = find_run_evidence(void_dir, TOKEN, attempt, run_id)
    r.check(vp is not None and payload is not None, f"half_frz_void/ 有本次证据: {TOKEN} a{attempt:03d} {run_id}",
            f"void_dir={void_dir}")
    if payload:
        r.check(payload["disposition"] == "rolled_back_unfrozen", "证据 disposition=rolled_back_unfrozen",
                payload.get("disposition"))
        r.check(payload["group_id"] == GID and payload["state_after"]["pin_state"] == "未冻"
                and payload["state_after"]["freeze_state_frozen"] == 0,
                "证据内状态快照=甲组干净未冻", str(payload.get("state_after")))
        r.check(all(t["state"] == "运行" for t in payload["state_after"]["tasks"]),
                "证据内任务快照全运行")
    cp, _ = find_run_evidence(crack_dir, TOKEN, attempt, run_id)
    r.check(cp is None, "同一 run 不得串入 half_frz_crack/", str(cp))


BASELINE_ID = 0


def main(argv=None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:], "void_to_unfrozen 验袋")
    c = Client(args.base_url)
    r = Report("void_to_unfrozen / 回未冻档")
    if not c.wait_health():
        print(f"API 不可达: {c.base}（请先启动后端，或用 run_checks.sh 一键拉起）")
        return 2

    r.section("准备：听法=开启半截回卷，甲组清到未冻，恢复孤儿并取事记基线")
    c.set_policy(True)
    c.ensure_unfrozen(GID)
    c.recover("void-bag-setup")
    global BASELINE_ID
    BASELINE_ID = c.event_max_id()
    r.check(True, f"事记基线 id={BASELINE_ID}")

    # 路径一：确认条未提交，显式断会话/导航（pagehide keepalive 等价调用）。
    r.section("路径一：half-frz-jia 弹确认 -> 不点提交 -> 断会话")
    run1 = f"void-jia-graceful-{tag()}"
    h1 = c.begin(GID, run1, sid=f"sid-{run1}")
    r.check(h1["token"] == TOKEN, "确认条半截号=half-frz-jia", h1.get("token"))
    r.check(h1["phase"] == "confirming" and h1["track"] == "void", "开启即 confirming/void 快照",
            f"{h1['phase']}/{h1['track']}")
    c.heartbeat(TOKEN, f"sid-{run1}")
    st, d1 = c.disconnect(TOKEN, sid=f"sid-{run1}")
    r.check(st == 200 and d1["phase"] == "voided", "断连请求返回 voided", f"status={st} body={d1}")
    assert_void_post_state(c, r, run1, h1["attempt"], "显式断连")

    # 路径二：前端进程被杀（无断连请求），心跳超时后重连恢复扫孤儿。
    r.section("路径二：进程死亡无断连 -> 心跳超时 -> 重连 /半截/恢复")
    run2 = f"void-jia-orphan-{tag()}"
    h2 = c.begin(GID, run2, sid=f"sid-{run2}")
    r.check(h2["token"] == TOKEN and h2["track"] == "void", "第二条 half-frz-jia 仍按 void 档快照",
            f"{h2['token']}/{h2['track']}")
    c.heartbeat(TOKEN, f"sid-{run2}")
    wait_ttl(c)
    rec = c.recover("void-bag-reconnect")
    hit = [x for x in rec.get("recovered", []) if x.get("run_id") == run2]
    r.check(len(hit) == 1 and hit[0]["phase"] == "voided", "重连恢复扫到本次孤儿并按 void 了结",
            f"count={rec.get('count')} recovered={[(x.get('run_id'), x.get('phase')) for x in rec.get('recovered', [])]}")
    assert_void_post_state(c, r, run2, h2["attempt"], "超时恢复")

    audit_control_names(r)
    return r.finish()


if __name__ == "__main__":
    raise SystemExit(main())
