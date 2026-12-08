#!/usr/bin/env python3
"""邻组对照袋 peer_no_crack.py —— 乙在甲前后各抄，禁误半截。

核心风险：对甲（grp-alpha / half-frz-jia）做半截确认/断会话时，
邻组乙（grp-beta / half-frz-yi）被误写半截卷或误落证据。

本袋按「乙前抄 -> 甲 -> 乙后抄 -> 甲回卷」的顺序，并核：
  1. 每次操作只在目标组建卷，另一组的半截卷最大 id 不增长（行级隔离）；
  2. 乙的两次同构场景号都对调为 half-frz-yi，证据组绑定 grp-beta；
  3. 甲的裂缝卷不被乙的后续操作改动（按 attempt 取回仍 cracked、证据文件不变）；
  4. 甲后来的 void 尝试只了结自己，乙在档裂缝保持 cracked（口档不串）；
  5. 两口证据里 half-frz-jia 永远绑 grp-alpha、half-frz-yi 永远绑 grp-beta。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from qa_baglib import Client, Report, evidence_dirs, find_run_evidence, parse_args, tag  # noqa: E402

ALPHA, JIA = "grp-alpha", "half-frz-jia"
BETA, YI = "grp-beta", "half-frz-yi"


def scenario(c: Client, r: Report, gid: str, token: str, rollback: bool,
             run_id: str, label: str) -> dict:
    """跑一次「弹确认 -> 不提交 -> 断连」，返回开启 DTO。"""
    r.section(f"场景 {label}: {gid} / {token} / 档={'void' if rollback else 'crack'} run={run_id}")
    c.set_policy(rollback)
    c.ensure_unfrozen(gid)
    c.recover(f"peer-setup-{run_id}")

    other = BETA if gid == ALPHA else ALPHA
    other_max_before = c.max_half_id_for_group(other)
    own_max_before = c.max_half_id_for_group(gid)

    h = c.begin(gid, run_id, sid=f"sid-{run_id}")
    r.check(h["token"] == token, f"半截号随组映射正确（口对调）: 期望 {token}", h.get("token"))
    expected_track = "void" if rollback else "crack"
    r.check(h["track"] == expected_track, "档位按当前听法快照", f"{h['track']} != {expected_track}")

    c.heartbeat(token, f"sid-{run_id}")
    st, d = c.disconnect(token, sid=f"sid-{run_id}")
    expected_phase = "voided" if rollback else "cracked"
    r.check(st == 200 and d["phase"] == expected_phase, f"断连后阶段={expected_phase}",
            f"status={st} phase={d.get('phase')}")
    # 后续回查需要终态 DTO（evidence_file 在了结时才落库）。
    terminal = d if isinstance(d, dict) and d.get("phase") == expected_phase else h

    # 行级隔离：目标组新增且仅新增本次卷；邻组没有任何新卷。
    other_max_after = c.max_half_id_for_group(other)
    own_max_after = c.max_half_id_for_group(gid)
    r.check(other_max_after == other_max_before,
            f"邻组 {other} 未被误建半截卷（max id {other_max_before}->{other_max_after}）",
            f"before={other_max_before} after={other_max_after}")
    r.check(own_max_after > own_max_before and h["id"] == own_max_after,
            "目标组只新增本次卷且为最新", f"own {own_max_before}->{own_max_after} new={h['id']}")

    # 钉态/任务面。
    pin = c.state(gid)
    want_pin = "未冻" if rollback else "半截冻"
    r.check(pin.get("pin_state") == want_pin, f"冻态钉={want_pin}", f"pin={pin.get('pin_state')}")
    tasks = c.tasks(gid)
    r.check(all(t["state"] == "运行" for t in tasks), f"{gid} 任务表保持运行")

    # 证据口绑定。
    void_dir, crack_dir = evidence_dirs(c)
    want_dir = void_dir if rollback else crack_dir
    wrong_dir = crack_dir if rollback else void_dir
    p, payload = find_run_evidence(want_dir, token, h["attempt"], run_id)
    r.check(p is not None and payload is not None, f"证据落在正确口目录 {want_dir.name}", str(p))
    if payload:
        r.check(payload["group_id"] == gid and payload["token"] == token,
                "证据 token/group 绑定正确，不串组", f"{payload.get('token')} {payload.get('group_id')}")
    wp, _ = find_run_evidence(wrong_dir, token, h["attempt"], run_id)
    r.check(wp is None, f"证据未误落另一口 {wrong_dir.name}", str(wp))
    # 返回断连终态 DTO（evidence_file/phase 已落库），供调用方按 attempt 回查比对。
    return terminal


def main(argv=None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:], "peer_no_crack 邻组对照袋")
    c = Client(args.base_url)
    r = Report("peer_no_crack / 邻组无误半截")
    if not c.wait_health():
        print(f"API 不可达: {c.base}")
        return 2

    stamp = tag()
    # 1) 乙在甲「前」各抄一次（crack 档，与随后甲场景同档，最易互相污染）。
    yi_before = scenario(c, r, BETA, YI, False, f"peer-yi-before-{stamp}", "乙前抄")
    yi_before_ref = (YI, yi_before["attempt"])

    # 2) 甲主场景（crack）。
    jia = scenario(c, r, ALPHA, JIA, False, f"peer-jia-main-{stamp}", "甲主场景")
    jia_ref = (JIA, jia["attempt"])

    # 乙前抄卷必须原样未动。
    r.section("回查：乙前抄裂缝卷不被甲流程改动")
    st, yb = c.hget(*yi_before_ref)
    r.check(st == 200 and yb["phase"] == "cracked" and yb["run_id"] == yi_before["run_id"]
            and yb["evidence_file"] == yi_before["evidence_file"],
            "乙前抄卷仍 cracked 且证据文件不变", f"{yb}")

    # 3) 乙在甲「后」再抄一次（新 attempt）。
    yi_after = scenario(c, r, BETA, YI, False, f"peer-yi-after-{stamp}", "乙后抄")
    yi_after_ref = (YI, yi_after["attempt"])

    # 甲主裂缝卷必须原样未动。
    r.section("回查：甲主裂缝卷不被乙后抄改动")
    st, jm = c.hget(*jia_ref)
    r.check(st == 200 and jm["phase"] == "cracked" and jm["run_id"] == jia["run_id"]
            and jm["evidence_file"] == jia["evidence_file"],
            "甲主裂缝卷仍 cracked 且证据文件不变", f"{jm}")

    # 4) 甲改走 void 档：只了结甲的新卷；乙两条裂缝继续在档。
    jia_void = scenario(c, r, ALPHA, JIA, True, f"peer-jia-void-{stamp}", "甲回卷对照")
    r.section("口档不串：甲 void 后乙裂缝仍可见")
    for ref, expect_run in ((yi_before_ref, yi_before["run_id"]), (yi_after_ref, yi_after["run_id"]),
                            (jia_ref, jia["run_id"])):
        st, h = c.hget(*ref)
        r.check(st == 200 and h["phase"] == "cracked" and h["run_id"] == expect_run,
                f"裂缝卷 {ref[0]}#a{ref[1]:03d} 仍在档", f"phase={h.get('phase')} run={h.get('run_id')}")
    st, jv = c.hget(JIA, jia_void["attempt"])
    r.check(st == 200 and jv["phase"] == "voided", "甲本次 void 卷已回卷", f"{jv.get('phase')}")

    v = c.verify()
    crack_refs = {(x["token"], x["attempt"]) for x in v.get("half_cracks", [])}
    r.check(yi_before_ref in crack_refs and yi_after_ref in crack_refs and jia_ref in crack_refs,
            "合缝卷同时解释乙前后与甲的三条裂缝", f"crack_refs={sorted(crack_refs)}")
    r.check(v.get("ok") is True and not [i for i in v.get("issues", []) if "grp-" in i],
            "无组级硬撕裂", str(v.get("issues")))

    # 5) 全量证据目录的 token<->group 绑定审计（防历史串档）。
    r.section("两口证据 token/组绑定全量审计")
    void_dir, crack_dir = evidence_dirs(c)
    mapping = {JIA: ALPHA, YI: BETA}
    bad = []
    scanned = 0
    for d in (void_dir, crack_dir):
        if not d.exists():
            continue
        for p in d.glob("half-frz-*.json"):
            scanned += 1
            try:
                pld = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            tok, gid = pld.get("token"), pld.get("group_id")
            if tok in mapping and mapping[tok] != gid:
                bad.append(f"{p.name}: {tok} -> {gid}")
    r.check(not bad, f"所有 half-frz 证据 token 与组绑定一致（扫描 {scanned} 份）", f"mismatch={bad}")

    print(f"\n  本袋戳记 {stamp}：乙前 a{yi_before['attempt']} / 甲 a{jia['attempt']} / "
          f"乙后 a{yi_after['attempt']} / 甲void a{jia_void['attempt']}")
    return r.finish()


if __name__ == "__main__":
    raise SystemExit(main())
