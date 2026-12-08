#!/usr/bin/env python3
"""对照袋 commit_full_freeze.py —— 确认条上点「确认提交挂起」的成功路径。

与两个断会话袋互为对照：同一条 half-frz-jia 二次确认，人这次点了提交，
必须走完整整组冻结，且：
  1. 提交 200，半卷 phase=committed，冻态钉 frozen=1/钉态「冻结」；
  2. 任务表甲两任务全部「冻结」；组册、冻组合缝一致（无硬撕裂）；
  3. 事记卷出现且仅出现一条 grp-alpha 已冻结的挂起成功事记（含 half-frz 号），
     另有半截提交事记；
  4. 提交路径不得在 half_frz_void/ 或 half_frz_crack/ 写本次 run 的证据；
  5. 重复提交同一半卷 -> 409；提交成功后再来断连 -> 幂等返回 committed，
     绝不能把已提交的正式冻结回滚成未冻；
  6. 结尾解冻复位，把甲组还给后续夹具。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from qa_baglib import Client, Report, evidence_dirs, parse_args, tag  # noqa: E402

GID, TOKEN = "grp-alpha", "half-frz-jia"


def main(argv=None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:], "commit_full_freeze 对照袋")
    c = Client(args.base_url)
    r = Report("commit_full_freeze / 提交成功对照")
    if not c.wait_health():
        print(f"API 不可达: {c.base}")
        return 2

    r.section("准备：回卷档、甲组未冻、恢复孤儿、取事记基线")
    c.set_policy(True)
    c.ensure_unfrozen(GID)
    c.recover("commit-bag-setup")
    baseline = c.event_max_id()
    r.check(True, f"事记基线 id={baseline}")

    r.section("开启 half-frz-jia 确认条并点确认提交")
    run_id = f"commit-jia-{tag()}"
    h = c.begin(GID, run_id, sid=f"sid-{run_id}")
    r.check(h["token"] == TOKEN and h["phase"] == "confirming", "确认条号与初始阶段", f"{h['token']} {h['phase']}")
    ref = h["half_ref"]
    st, res = c.commit(TOKEN, sid=f"sid-{run_id}")
    r.check(st == 200 and res.get("half", {}).get("phase") == "committed", "提交返回 200 且半卷 committed",
            f"status={st} body={res}")
    r.check(res.get("freeze_state", {}).get("frozen") == 1, "提交即正式冻结 freeze_state.frozen=1",
            str(res.get("freeze_state")))
    r.check(ref in (res.get("freeze_state", {}).get("reason") or ""), "冻结原因绑定 half_ref 可核",
            res.get("freeze_state", {}).get("reason"))

    r.section("五面并核：挂起手结果 / 冻态钉 / 任务表 / 组册 / 合缝 / 事记")
    pin = c.state(GID)
    r.check(int(pin["frozen"]) == 1 and pin.get("pin_state") == "冻结", "冻态钉=冻结",
            f"frozen={pin['frozen']} pin={pin.get('pin_state')}")
    r.check(pin.get("half", {}).get("phase") == "committed", "冻态钉挂接卷=committed", str(pin.get("half")))

    tasks = c.tasks(GID)
    r.check(len(tasks) == 2 and all(t["state"] == "冻结" for t in tasks), "任务表甲全部冻结",
            f"{[(t['id'], t['state']) for t in tasks]}")

    g = c.group(GID)
    r.check(bool(g["frozen"]) and g.get("pin_state") == "冻结", "组册冻态=冻结", str(g.get("pin_state")))

    v = c.verify()
    hard_alpha = [i for i in v.get("issues", []) if GID in i]
    r.check(v.get("ok") is True and not hard_alpha, "冻组合缝无硬撕裂",
            f"ok={v.get('ok')} issues={v.get('issues')} seam={v.get('seam')}")

    after = c.events_after(baseline)
    freeze_events = [e for e in after if e["kind"] == "挂起" and GID in e["detail"] and "已冻结" in e["detail"]]
    submit_events = [e for e in after if e["kind"] == "半截提交" and ref in e["detail"]]
    r.check(len(freeze_events) == 1 and ref in freeze_events[0]["detail"],
            "恰有一条含 half_ref 的 grp-alpha 挂起成功事记",
            f"freeze_events={[(e['id'], e['detail']) for e in freeze_events]}")
    r.check(len(submit_events) == 1, "另有一条半截提交事记", f"submit={[e['detail'] for e in submit_events]}")

    r.section("提交路径不落两档裂缝/回卷证据")
    void_dir, crack_dir = evidence_dirs(c)
    leaked = []
    for d, mouth in ((void_dir, "void"), (crack_dir, "crack")):
        if d.exists():
            for p in d.glob(f"*{run_id}*.json"):
                leaked.append(f"{mouth}:{p.name}")
    r.check(not leaked, "committed 尝试不在 half_frz_void/crack 写证据", f"leaked={leaked}")

    r.section("竞争/幂等护栏：重复提交 409；提交后断连不得回滚")
    st2, again = c.commit(TOKEN, sid=f"sid-{run_id}")
    r.check(st2 == 409, "同一半卷重复提交被拒 409", f"status={st2} body={again}")
    st3, d = c.disconnect(TOKEN, sid=f"sid-{run_id}")
    r.check(st3 == 200 and d.get("phase") == "committed", "提交后断连幂等返回 committed",
            f"status={st3} phase={d.get('phase')}")
    pin2 = c.state(GID)
    tasks2 = c.tasks(GID)
    r.check(int(pin2["frozen"]) == 1 and pin2.get("pin_state") == "冻结", "断连没有把已提交冻结回滚",
            f"frozen={pin2['frozen']} pin={pin2.get('pin_state')}")
    r.check(all(t["state"] == "冻结" for t in tasks2), "任务表仍全部冻结",
            f"{[(t['id'], t['state']) for t in tasks2]}")

    r.section("复位：解冻甲组，交还干净未冻")
    st4, th = c.thaw(GID)
    r.check(st4 == 200 and int(th["frozen"]) == 0, "解冻成功", f"status={st4} {th}")
    for _ in range(30):
        ts = c.tasks(GID)
        if all(t["state"] == "运行" for t in ts):
            break
        import time as _t
        _t.sleep(0.1)
    r.check(c.state(GID).get("pin_state") == "未冻"
            and all(t["state"] == "运行" for t in c.tasks(GID)), "复位后甲干净未冻、任务运行")
    return r.finish()


if __name__ == "__main__":
    raise SystemExit(main())
