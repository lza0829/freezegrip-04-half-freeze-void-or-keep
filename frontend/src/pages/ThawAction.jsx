import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";

// 解冻确认席超时秒数。超时后确认撤回，用户只能从「另一口」（冻态钉）核对后再办。
const THAW_CONFIRM_TIMEOUT_S = 20;

export default function ThawAction() {
  const [groups, setGroups] = useState([]);
  const [gid, setGid] = useState("grp-alpha");
  const [barOpen, setBarOpen] = useState(false);
  const [countdown, setCountdown] = useState(THAW_CONFIRM_TIMEOUT_S);
  const [timedOut, setTimedOut] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const timerRef = useRef(null);

  useEffect(() => {
    api.groups().then((g) => {
      setGroups(g);
      if (g[0]) setGid(g[0].id);
    });
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
    };
  }, []);

  // 解冻确认席倒计时：到点自动走开（不调用解冻），亮出另一口。
  useEffect(() => {
    if (!barOpen) return;
    setCountdown(THAW_CONFIRM_TIMEOUT_S);
    setTimedOut(false);
    timerRef.current = setInterval(() => {
      setCountdown((c) => {
        if (c <= 1) {
          clearInterval(timerRef.current);
          timerRef.current = null;
          setBarOpen(false);
          setTimedOut(true);
          setMsg("解冻确认席超时未操作：本次解冻确认已撤回，组状态不变。请从另一口「冻态钉」核对后重新发起。");
          return 0;
        }
        return c - 1;
      });
    }, 1000);
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
    };
  }, [barOpen, gid]);

  const openBar = () => {
    setErr("");
    setMsg("");
    setTimedOut(false);
    setBarOpen(true);
  };

  const run = async () => {
    setErr("");
    setBusy(true);
    try {
      await api.thaw(gid);
      if (timerRef.current) clearInterval(timerRef.current);
      setBarOpen(false);
      setMsg(`${gid} 已解冻`);
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const cancel = () => {
    if (timerRef.current) clearInterval(timerRef.current);
    setBarOpen(false);
    setMsg("解冻确认已取消，组状态不变。");
  };

  return (
    <div className="card">
      <h2>解冻手</h2>
      <p className="muted">
        解冻也走独立确认席；确认席有超时，超时走开后改从<span className="half-code">冻态钉</span>另一口核对。
        本页控件名一律使用 <code>thaw-confirm-*</code> / <code>thaw-timeout-*</code>，
        与挂起手半截确认的 <code>half-frz-*</code> 控件名互不共用。
      </p>
      <div className="row">
        <select
          value={gid}
          onChange={(e) => setGid(e.target.value)}
          data-testid="thaw-group-select"
        >
          {groups.map((g) => (
            <option key={g.id} value={g.id}>
              {g.name}（{g.id}）
            </option>
          ))}
        </select>
        <button type="button" onClick={openBar} data-testid="thaw-open-confirm-btn">
          解冻整组（弹确认席）
        </button>
      </div>

      {barOpen && (
        <section className="confirm-bar thaw-bar" data-testid="thaw-confirm-bar" aria-label="解冻二次确认席">
          <div className="confirm-bar-head">
            <span className="confirm-title">解冻确认席 · {gid}</span>
            <span className="tag ice" data-testid="thaw-confirm-countdown">
              超时倒计时 {countdown}s
            </span>
          </div>
          <p className="muted confirm-hint">
            确认后冻态钉置未冻、冻结任务恢复运行，积压信号与挂起写按听法投递/写出。
            倒计时结束未确认，确认席自动撤回。
          </p>
          <div className="row confirm-actions">
            <button
              type="button"
              className="btn-primary"
              onClick={run}
              disabled={busy}
              data-testid="thaw-confirm-submit"
            >
              确认解冻
            </button>
            <button type="button" onClick={cancel} data-testid="thaw-confirm-cancel">
              取消解冻
            </button>
            <Link to="/freeze-state" className="half-window-link" data-testid="thaw-confirm-pin-entry">
              先看冻态钉 →
            </Link>
          </div>
        </section>
      )}

      {timedOut && (
        <div className="settle-box settle-timeout" data-testid="thaw-timeout-notice">
          <p>{msg}</p>
          <div className="row">
            <Link to="/freeze-state" className="half-window-link" data-testid="thaw-timeout-alt-exit">
              从另一口「冻态钉」核对并续办 →
            </Link>
            <button type="button" onClick={openBar} data-testid="thaw-timeout-reopen">
              重新发起解冻
            </button>
          </div>
        </div>
      )}

      {msg && !timedOut && <p className="okmsg" data-testid="thaw-action-msg">{msg}</p>}
      {err && <p className="err" data-testid="thaw-action-error">{err}</p>}
    </div>
  );
}
