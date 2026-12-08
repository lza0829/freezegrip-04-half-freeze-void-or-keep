#!/usr/bin/env python3
"""验袋 keep_crack_visible.py —— 留半截裂缝档（half_frz_crack）。

场景：听法「半截挂起回卷」关闭。挂起手对甲弹 half-frz-jia 二次确认，人不提交，
断会话后必须留下可核的半截冻裂缝：
  1. 重连后 half-frz 号可核（GET /半截/{token}?attempt=）；
  2. 冻态钉 raw frozen=0 但 pin_state=「半截冻」，不得读成干净未冻；组册同态；
  3. 任务表仍全部运行（正式冻结从未提交），冻组合缝 seam=裂缝在档，
     half_cracks/notes 给出含 half-frz 号与「未提交/未完成挂起」的解释；
  4. half_frz_crack/ 证据可核，half_frz_void/ 不得混入同一 run；
  5. 口对调：对乙 grp-beta 同构弹确认再断会话，号必须对调为 half-frz-yi，
     钉态/合缝/证据全部随乙；
  6. 心跳超时孤儿经重连恢复同样落 crack 口。

本袋刻意不销缝、不续冻：裂缝要保持可见。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from qa_baglib import (  # noqa: E402
    Client, Report, evidence_dirs, find_run_evidence, parse_args, tag, wait_ttl,
)

ALPHA, JIA = "grp-alpha", "half-frz-jia"
BETA, YI = "grp-beta", "half-frz-yi"
BASELINE_ID = 0


def assert_crack_state(c: Client, r: Report, gid: str, token: str, run_id: str,
                       attempt: int, label: str, *, via_recovery: bool = False) -> None:
    r.section(f"裂缝可见并核（{label} {token} a{attempt:03d} run={run_id}）")
    st, h = c.hget(token, attempt)
    r.check(st == 200 and h["phase"] == "cracked", "半截卷终态=cracked（裂缝保留）", f"status={st} h={h}")
    r.check(h["run_id"] == run_id and h["track"] == "crack", "卷号/run_id/档位可核且为 crack 快照",
            f"{h.get('run_id')} {h.get('track')}")

    pin = c.state(gid)
    r.check(int(pin["frozen"]) == 0, "冻态钉 raw frozen 位仍为 0（正式冻结未提交）", str(pin))
    r.check(pin.get("pin_state") == "半截冻", "冻态钉读作「半截冻」——不得读成干净未冻",
            f"pin_state={pin.get('pin_state')}")
    r.check(pin.get("half") and pin["half"]["token"] == token and pin["half"]["phase"] == "cracked"
            and pin["half"]["run_id"] == run_id,
            "冻态钉挂接本次裂缝卷", str(pin.get("half")))

    g = c.group(gid)
    r.check(g.get("pin_state") == "半截冻" and g.get("half", {}).get("token") == token,
            "组册同样显示半截冻与对应 half-frz 号", f"pin={g.get('pin_state')} half={g.get('half')}")

    tasks = c.tasks(gid)
    states = {t["state"] for t in tasks}
    r.check(states == {"运行"}, "任务表仍全部运行（未提交则无整冻）", f"states={states}")

    v = c.verify()
    cracks = {(x["token"], x["attempt"]): x for x in v.get("half_cracks", [])}
    key = (token, attempt)
    r.check(key in cracks, "冻组合缝 half_cracks 含本次未完成挂起", f"seam={v.get('seam')} keys={list(cracks)}")
    if key in cracks:
        expl = cracks[key].get("explanation", "")
        r.check(token in expl and ("未提交" in expl or "未完成挂起" in expl),
                "合缝解释含 half-frz 号与未提交/未完成挂起语义", expl)
        r.check(any(token in n for n in v.get("notes", [])), "notes 通道同步给出合缝解释")
    hard = [i for i in v.get("issues", []) if gid in i]
    r.check(v.get("ok") is True and not hard, "无硬撕裂（裂缝是登记在案的中间态，不是冻态/任务对不上）",
            f"ok={v.get('ok')} issues={v.get('issues')}")

    after = c.events_after(BASELINE_ID)
    success = [e for e in after if e["kind"] == "挂起" and gid in e["detail"] and "已冻结" in e["detail"]]
    r.check(not success, "场景窗口无该组挂起成功事记", f"{[(e['id'], e['kind'], e['detail'][:50]) for e in success]}")

    void_dir, crack_dir = evidence_dirs(c)
    cp, payload = find_run_evidence(crack_dir, token, attempt, run_id)
    r.check(cp is not None and payload is not None, f"half_frz_crack/ 有裂缝证据 {cp}", f"crack_dir={crack_dir}")
    if payload:
        r.check(payload["disposition"] == "crack_visible", "证据 disposition=crack_visible", payload.get("disposition"))
        r.check(payload["group_id"] == gid, "证据组绑定正确（口对调不串组）", payload.get("group_id"))
        r.check(payload["state_after"]["pin_state"] == "半截冻"
                and payload["state_after"]["freeze_state_frozen"] == 0,
                "证据快照=半截冻且未整冻", str(payload.get("state_after")))
        if via_recovery:
            r.check("heartbeat_timeout" in payload.get("reason", ""),
                    "超时恢复路径的证据原因标注 heartbeat_timeout", payload.get("reason"))
    vp, _ = find_run_evidence(void_dir, token, attempt, run_id)
    r.check(vp is None, "同一 run 不得串入 half_frz_void/", str(vp))
    return h


def main(argv=None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:], "keep_crack_visible 验袋")
    c = Client(args.base_url)
    r = Report("keep_crack_visible / 留半截档")
    if not c.wait_health():
        print(f"API 不可达: {c.base}")
        return 2

    r.section("准备：听法=关闭半截回卷（留裂缝），甲乙清到未冻，取事记基线")
    c.set_policy(False)
    c.ensure_unfrozen(ALPHA)
    c.ensure_unfrozen(BETA)
    c.recover("crack-bag-setup")
    global BASELINE_ID
    BASELINE_ID = c.event_max_id()
    r.check(True, f"事记基线 id={BASELINE_ID}")

    # 甲：显式断会话 -> crack
    r.section("甲档：half-frz-jia 确认条未提交 -> 断会话留裂缝")
    run_jia = f"crack-jia-{tag()}"
    h_jia = c.begin(ALPHA, run_jia, sid=f"sid-{run_jia}")
    r.check(h_jia["token"] == JIA and h_jia["track"] == "crack"
            and h_jia.get("policy_half_freeze_rollback") == 0,
            "甲号=half-frz-jia 且快照 crack 档（听法回卷关）", f"{h_jia['token']} {h_jia['track']}")
    c.heartbeat(JIA, f"sid-{run_jia}")
    st, d = c.disconnect(JIA, sid=f"sid-{run_jia}")
    r.check(st == 200 and d["phase"] == "cracked", "断连返回 cracked", f"status={st} {d.get('phase')}")
    assert_crack_state(c, r, ALPHA, JIA, run_jia, h_jia["attempt"], "甲显式断连")

    # 口对调：乙同构
    r.section("口对调：乙 grp-beta 同构弹确认 half-frz-yi -> 断会话，号与档必须对调")
    run_yi = f"crack-yi-swap-{tag()}"
    h_yi = c.begin(BETA, run_yi, sid=f"sid-{run_yi}")
    r.check(h_yi["token"] == YI, "乙的半截号对调为 half-frz-yi（不得仍是 jia）", h_yi.get("token"))
    r.check(h_yi["track"] == "crack", "乙同档位快照 crack", h_yi.get("track"))
    st, d2 = c.disconnect(YI, sid=f"sid-{run_yi}")
    r.check(st == 200 and d2["phase"] == "cracked", "乙断连返回 cracked", f"status={st} {d2.get('phase')}")
    assert_crack_state(c, r, BETA, YI, run_yi, h_yi["attempt"], "乙口对调")

    # 甲再走一条心跳超时孤儿恢复 -> crack（证明恢复也接 crack 口）
    r.section("甲孤儿：进程死亡无断连 -> TTL 后重连恢复 -> 仍落 crack 口")
    run_jia2 = f"crack-jia-orphan-{tag()}"
    h_jia2 = c.begin(ALPHA, run_jia2, sid=f"sid-{run_jia2}")
    r.check(h_jia2["token"] == JIA, "第二条甲卷号仍为 half-frz-jia", h_jia2.get("token"))
    c.heartbeat(JIA, f"sid-{run_jia2}")
    wait_ttl(c)
    rec = c.recover("crack-bag-reconnect")
    hit = [x for x in rec.get("recovered", []) if x.get("run_id") == run_jia2]
    r.check(len(hit) == 1 and hit[0]["phase"] == "cracked", "超时孤儿按 crack 了结",
            f"recovered={[(x.get('run_id'), x.get('phase')) for x in rec.get('recovered', [])]}")
    assert_crack_state(c, r, ALPHA, JIA, run_jia2, h_jia2["attempt"], "甲超时恢复", via_recovery=True)

    r.section("保持可见：汇总当前在档裂缝号")
    v = c.verify()
    refs = sorted(x["half_ref"] for x in v.get("half_cracks", []))
    print(f"  当前 half_cracks: {refs}")
    r.check(any(x["token"] == JIA for x in v.get("half_cracks", [])), "half-frz-jia 重连后可核")
    r.check(any(x["token"] == YI for x in v.get("half_cracks", [])), "half-frz-yi 口对调后可核")
    return r.finish()


if __name__ == "__main__":
    raise SystemExit(main())
