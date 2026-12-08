#!/usr/bin/env python3
"""附加收口往返验证 qa_seal_roundtrip.py（非任务指定六袋之一）。

任务把「半截怎么记、重连怎么续」留给实现；本仓库的续办路径是半截冻窗口里的：
  * 续冻合缝 POST /半截/{token}/续冻  {"attempt": N}  —— cracked 卷补完正式整冻；
  * 回卷销缝 POST /半截/{token}/销缝  {"attempt": N}  —— cracked 卷解除并补 void 口证据。
本袋在独立临时库/端口上验证：attempt 精确定位（同号多条 cracked 不串卷）、
销缝证据 disposition=crack_sealed_to_void、续冻产生整冻+挂起事记、
重复收口 409、坏 attempt 404、空 body 兼容最新卷、全部销完后 /合缝=合缝。
仅标准库 + qa_baglib。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from qa_baglib import Client, Report, evidence_dirs, find_run_evidence, parse_args, tag  # noqa: E402

GID, TOKEN = "grp-alpha", "half-frz-jia"


def crack_one(c: Client, r: Report, run_id: str) -> dict:
    h = c.begin(GID, run_id, sid=f"sid-{run_id}")
    st, d = c.disconnect(TOKEN, sid=f"sid-{run_id}")
    r.check(st == 200 and d["phase"] == "cracked", f"准备裂缝卷 {run_id} -> cracked", f"{st} {d.get('phase')}")
    return d


def main(argv=None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:], "qa_seal_roundtrip 收口往返")
    c = Client(args.base_url)
    r = Report("qa_seal_roundtrip / 续冻合缝·回卷销缝")
    if not c.wait_health():
        print(f"API 不可达: {c.base}")
        return 2

    c.set_policy(False)
    c.ensure_unfrozen(GID)
    c.recover("seal-smoke-setup")
    void_dir, crack_dir = evidence_dirs(c)
    stamp = tag()

    # A) 回卷销缝：显式 attempt，补 crack_sealed_to_void 证据。
    r.section("A. 销缝（attempt 精确定位 + void 补证）")
    ra = f"seal-void-a-{stamp}"
    da = crack_one(c, r, ra)
    a = da["attempt"]
    st, sa = c.seal_crack(TOKEN, a, "void")
    r.check(st == 200 and sa.get("phase") == "voided", "销缝返回 200/voided", f"status={st} body={sa}")
    st, ga = c.hget(TOKEN, a)
    r.check(st == 200 and ga["phase"] == "voided", "按 attempt 回查已 voided", f"{ga.get('phase')}")
    pin = c.state(GID)
    r.check(pin.get("pin_state") == "未冻" and int(pin["frozen"]) == 0, "销缝后钉态干净未冻",
            f"pin={pin.get('pin_state')}")
    vp, vpay = find_run_evidence(void_dir, TOKEN, a, ra)
    r.check(vp is not None and vpay is not None and vpay.get("disposition") == "crack_sealed_to_void",
            "void 口补销缝证据且 disposition 正确", f"vp={vp} pay={str(vpay)[:200]}")
    if vpay:
        r.check("销缝" in vpay.get("seam_explanation", "") and vpay.get("reason") == "crack_sealed_to_void",
                "销缝证据解释/reason 可核", vpay.get("reason"))
        r.check(vpay["state_after"]["pin_state"] == "未冻", "销缝证据快照为了结后未冻")
    cp, _ = find_run_evidence(crack_dir, TOKEN, a, ra)
    r.check(cp is not None, "原 crack_visible 证据保留（销缝是追加 void 补证，不抹裂缝史）", str(cp))
    st, _ = c.seal_crack(TOKEN, a, "void")
    r.check(st == 409, "对已 voided 卷重复销缝 -> 409", f"status={st}")
    st, _ = c.seal_crack(TOKEN, 99999, "void")
    r.check(st == 404, "销缝不存在的 attempt -> 404", f"status={st}")

    # B) 续冻合缝：cracked -> committed + 整组冻结 + 挂起事记带 half_ref。
    r.section("B. 续冻合缝（cracked -> 正式整冻）")
    rb = f"seal-commit-b-{stamp}"
    db = crack_one(c, r, rb)
    b = db["attempt"]
    ref_b = f"{TOKEN}#a{b:03d}"
    st, sb = c.seal_crack(TOKEN, b, "commit")
    r.check(st == 200 and sb.get("half", {}).get("phase") == "committed", "续冻返回 200 且半卷 committed",
            f"status={st} body={str(sb)[:200]}")
    pin = c.state(GID)
    r.check(int(pin["frozen"]) == 1 and pin.get("pin_state") == "冻结", "续冻后冻态钉=冻结", str(pin))
    r.check(all(t["state"] == "冻结" for t in c.tasks(GID)), "续冻后任务全冻结")
    evs = [e for e in c.events() if e["kind"] == "挂起" and ref_b in e.get("detail", "")]
    r.check(bool(evs), f"存在含 {ref_b} 的裂缝续提挂起成功事记",
            f"{[(e['id'], e['detail']) for e in c.events() if e['kind']=='挂起'][-3:]}")
    st, _ = c.seal_crack(TOKEN, b, "commit")
    r.check(st == 409, "对已 committed 卷重复续冻 -> 409", f"status={st}")
    c.thaw(GID)
    r.check(all(t["state"] == "运行" for t in c.tasks(GID)), "复位解冻后任务回运行")

    # C) 同号两条 cracked：销旧 attempt 不得动新卷；再销新卷后全合缝。
    r.section("C. attempt 隔离：旧裂缝销缝不波及最新裂缝")
    ro = f"seal-old-c-{stamp}"
    dn = crack_one(c, r, ro)
    m = dn["attempt"]
    rn = f"seal-new-c-{stamp}"
    dnew = crack_one(c, r, rn)
    m2 = dnew["attempt"]
    r.check(m2 > m, "两条裂缝 attempt 递增", f"old={m} new={m2}")
    st, so = c.seal_crack(TOKEN, m, "void")
    r.check(st == 200 and so.get("phase") == "voided", "旧卷按 attempt 销缝成功", f"{st} {so.get('phase')}")
    st, hold_new = c.hget(TOKEN, m2)
    r.check(hold_new["phase"] == "cracked", "最新裂缝卷未被旧卷销缝波及", hold_new.get("phase"))
    r.check(c.state(GID).get("pin_state") == "半截冻", "最新裂缝仍在 -> 钉态半截冻")
    st, sn = c.seal_crack(TOKEN, m2, "void")  # 显式 attempt
    r.check(st == 200 and sn.get("phase") == "voided", "新卷销缝成功", f"{st} {sn.get('phase')}")
    r.check(c.state(GID).get("pin_state") == "未冻", "两条都销后钉态回未冻")

    # D) 空 body 兼容：不带 attempt 时作用于最新 cracked 卷（前端旧调用形态）。
    r.section("D. 空 body 兼容最新卷")
    rd = f"seal-latest-d-{stamp}"
    dd = crack_one(c, r, rd)
    st, sd = c.call("POST", f"/半截/{TOKEN}/销缝", {})
    r.check(st == 200 and sd.get("phase") == "voided" and sd.get("attempt") == dd["attempt"],
            "空 body 销缝作用于最新卷", f"status={st} attempt={sd.get('attempt')} expect={dd['attempt']}")

    r.section("终态合缝核对")
    v = c.verify()
    r.check(v.get("ok") is True and v.get("seam") == "合缝" and v.get("half_cracks") == [],
            "临时库所有裂缝均已收口，冻组合缝=合缝",
            f"seam={v.get('seam')} cracks={[(x['token'],x['attempt']) for x in v.get('half_cracks',[])]} issues={v.get('issues')}")
    c.ensure_unfrozen(GID)
    return r.finish()


if __name__ == "__main__":
    raise SystemExit(main())
