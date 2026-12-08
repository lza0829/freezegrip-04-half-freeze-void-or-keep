#!/usr/bin/env python3
"""夹具/验袋 submit_while_nav_away.py —— 断会话请求未返回时另一线程点提交。

不得与口档对打：断连恢复（void/crack 两档）与确认提交是同一半卷上的竞争迁移，
后端用 token 锁 + 条件 UPDATE 串行化，本袋用多线程真实重叠压测并逐轮核不变量：

  * 每轮先开一条新 half-frz-jia（按当前听法决定断连赢家的档位）；
  * 三种交叠：
      H  断连带 hold_ms（服务端临界区停留，钩子），提交在其在途时到达 -> 断连赢；
      R  Barrier 同时发断连与提交（无延迟）-> 任意一方赢，状态必须自洽；
      S  先提交、稍后发断连 -> 提交赢，断连幂等返回 committed；
  * 逐轮断言：
      - 最终阶段与提交响应严格对应（commit 200 当且仅当 committed）；
      - committed => 甲组 frozen=1、任务全冻结、有挂起成功事记、两口无该 run 证据；
      - voided/cracked => 甲组 frozen=0、任务全运行、提交得 409、对应口有且仅有
        本次 attempt/run 的证据、另一口无；
      - 全程无 5xx、无 database is locked；
  * 两档听法（rollback 开/关）各跑若干轮，证明不与口档对打；
  * 最后统计赢家分布，要求两种赢家都真实出现过（H 保证断连赢、S 保证提交赢）。
"""
from __future__ import annotations

import argparse
import threading
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from qa_baglib import Client, Report, evidence_dirs, find_run_evidence, tag  # noqa: E402

GID, TOKEN = "grp-alpha", "half-frz-jia"


def run_round(c: Client, r: Report, round_no: int, track_rollback: bool,
              kind: str, hold_ms: int, hooks_on: bool) -> str:
    run_id = f"race-{'v' if track_rollback else 'c'}-{kind}-{round_no}-{tag()}"
    c.set_policy(track_rollback)
    c.ensure_unfrozen(GID)
    c.recover(f"race-setup-{run_id}")
    h = c.begin(GID, run_id, sid=f"race-sid-{run_id}")
    attempt = h["attempt"]
    ref = h["half_ref"]
    box: dict = {}
    barrier = threading.Barrier(2) if kind == "R" else None

    def do_disconnect():
        if barrier is not None:
            barrier.wait()
        if kind == "H":
            box["disc"] = c.disconnect(TOKEN, sid=f"race-sid-{run_id}", delay_ms=hold_ms if hooks_on else 0)
        elif kind == "S":
            time.sleep(0.05)  # 让提交先落
            box["disc"] = c.disconnect(TOKEN, sid=f"race-sid-{run_id}")
        else:
            box["disc"] = c.disconnect(TOKEN, sid=f"race-sid-{run_id}")

    def do_commit():
        if barrier is not None:
            barrier.wait()
        if kind == "H":
            time.sleep(max(0.08, hold_ms / 1000.0 * 0.3))  # 断连仍在服务端临界区时到达
            box["sub"] = c.commit(TOKEN, sid=f"race-sid-{run_id}")
        elif kind == "S":
            box["sub"] = c.commit(TOKEN, sid=f"race-sid-{run_id}")
        else:
            box["sub"] = c.commit(TOKEN, sid=f"race-sid-{run_id}")

    t1 = threading.Thread(target=do_disconnect, daemon=True)
    t2 = threading.Thread(target=do_commit, daemon=True)
    t1.start(); t2.start(); t1.join(30); t2.join(30)
    time.sleep(0.1)

    dst, dbody = box.get("disc", (0, {"detail": "no disc result"}))
    sst, sbody = box.get("sub", (0, {"detail": "no sub result"}))
    st, final = c.hget(TOKEN, attempt)
    phase = final.get("phase") if st == 200 else None
    pin = c.state(GID)
    tasks = c.tasks(GID)
    void_dir, crack_dir = evidence_dirs(c)
    vp, vpay = find_run_evidence(void_dir, TOKEN, attempt, run_id)
    cp, cpay = find_run_evidence(crack_dir, TOKEN, attempt, run_id)

    prefix = f"[r{round_no}/{ 'void' if track_rollback else 'crack'}/{kind}]"
    # 无 5xx / 锁错误
    no5xx = dst < 500 and sst < 500
    no_lock = all("database is locked" not in str(x) for x in (dbody, sbody))
    r.check(no5xx and no_lock, f"{prefix} 两请求无 5xx/锁错误",
            f"disc={dst} sub={sst} d={str(dbody)[:120]} s={str(sbody)[:120]}")

    # 提交响应与终态严格对应
    commit_won = (sst == 200 and isinstance(sbody, dict) and sbody.get("half", {}).get("phase") == "committed")
    r.check(commit_won == (phase == "committed"),
            f"{prefix} 提交胜出与终态 committed 严格一致",
            f"sub_status={sst} phase={phase} sub_body={str(sbody)[:160]}")

    if phase == "committed":
        r.check(int(pin["frozen"]) == 1 and pin.get("pin_state") == "冻结",
                f"{prefix} 提交赢：冻态钉=冻结", str(pin.get("pin_state")))
        r.check(all(t["state"] == "冻结" for t in tasks), f"{prefix} 提交赢：任务全冻结")
        evs = [e for e in c.events() if e["id"] > 0 and ref in e["detail"] and e["kind"] == "挂起"]
        # 事件列表按 id 倒序，ref 绑定的挂起事记应存在
        r.check(bool(evs), f"{prefix} 提交赢：存在 {ref} 挂起成功事记")
        r.check(vp is None and cp is None, f"{prefix} 提交赢：两口无该 run 证据", f"v={vp} c={cp}")
        c.thaw(GID)  # 复位供下一轮
    elif phase in ("voided", "cracked"):
        want_track = "void" if phase == "voided" else "crack"
        r.check(phase == ("voided" if track_rollback else "cracked"),
                f"{prefix} 断连赢：终态符合本轮听法档 {want_track}", f"phase={phase} policy_rollback={track_rollback}")
        r.check(int(pin["frozen"]) == 0 and pin.get("pin_state") == ("未冻" if phase == "voided" else "半截冻"),
                f"{prefix} 断连赢：冻态钉与档一致", f"pin={pin.get('pin_state')}")
        r.check(all(t["state"] == "运行" for t in tasks), f"{prefix} 断连赢：任务全运行")
        r.check(sst == 409, f"{prefix} 提交落败得到 409（不得与口档对打）", f"sub_status={sst} body={str(sbody)[:160]}")
        if phase == "voided":
            r.check(vp is not None and vpay is not None and vpay.get("run_id") == run_id,
                   f"{prefix} void 口证据唯一可核", str(vp))
            r.check(cp is None, f"{prefix} crack 口无此 run")
        else:
            r.check(cp is not None and cpay is not None and cpay.get("run_id") == run_id,
                   f"{prefix} crack 口证据唯一可核", str(cp))
            r.check(vp is None, f"{prefix} void 口无此 run")
    else:
        r.check(False, f"{prefix} 出现未知终态", f"phase={phase} h={final}")

    winner = "commit" if phase == "committed" else f"disconnect-{phase}"
    print(f"  {prefix} -> {winner}  (disc={dst}, sub={sst})")
    return winner


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="submit_while_nav_away 竞争夹具/验袋")
    p.add_argument("--base-url", default=None)
    p.add_argument("--rounds", type=int, default=8, help="每档 R 类纯并发轮数")
    p.add_argument("--hold-ms", type=int, default=400)
    ns = p.parse_args(argv if argv is not None else sys.argv[1:])
    c = Client(ns.base_url)
    r = Report("submit_while_nav_away / 断连×提交竞争")
    if not c.wait_health():
        print(f"API 不可达: {c.base}")
        return 2
    cfg = c.config()
    hooks_on = bool(cfg.get("test_hooks"))
    r.check(hooks_on, "服务端测试钩子 HALF_TEST_HOOKS=1（H 类确定性断连赢轮可用）；否则 H 退化为纯并发",
            f"cfg={cfg}")

    winners: list[str] = []
    for rollback in (True, False):
        r.section(f"听法档 rollback={rollback}（{'void 口' if rollback else 'crack 口'}）")
        # 确定性顺序轮：H（断连在途）与 S（提交先行）各一轮
        winners.append(run_round(c, r, 100 + (0 if rollback else 1), rollback, "H", ns.hold_ms, hooks_on))
        winners.append(run_round(c, r, 200 + (0 if rollback else 1), rollback, "S", ns.hold_ms, hooks_on))
        # 纯并发多轮
        for i in range(ns.rounds):
            winners.append(run_round(c, r, i + 1, rollback, "R", ns.hold_ms, hooks_on))

    c.recover("race-bag-final-cleanup")
    c.ensure_unfrozen(GID)

    r.section("赢家分布与覆盖")
    n_commit = winners.count("commit")
    n_disc_void = winners.count("disconnect-voided")
    n_disc_crack = winners.count("disconnect-cracked")
    print(f"  总轮数={len(winners)} 提交赢={n_commit} 断连赢(void)={n_disc_void} 断连赢(crack)={n_disc_crack}")
    r.check(n_commit > 0, "竞争中提交胜出至少一次（S 类保证）")
    r.check(n_disc_void + n_disc_crack > 0, "竞争中断连恢复胜出至少一次（H/R 类）")
    r.check(n_disc_void > 0 and n_disc_crack > 0, "两种口档下断连赢家都出现，且各自落对的口")
    return r.finish()


if __name__ == "__main__":
    raise SystemExit(main())
