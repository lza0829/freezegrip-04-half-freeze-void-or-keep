import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api";

// 甲=grp-alpha -> half-frz-jia；乙=grp-beta -> half-frz-yi。
// 真实号以 /半截/.../开启 返回的 token 为准，这里只给未开条时的兜底。
const FALLBACK_TOKEN = {
  "grp-alpha": "half-frz-jia",
  "grp-beta": "half-frz-yi",
};

function newSessionId() {
  if (typeof crypto !== "undefined" && crypto.randomUUID) return `ui-${crypto.randomUUID()}`;
  return `ui-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

export default function FreezeAction() {
  const [groups, setGroups] = useState([]);
  const [gid, setGid] = useState("grp-alpha");
  const [reason, setReason] = useState("运维挂起");
  const [half, setHalf] = useState(null); // 开启确认条后返回的半截卷 DTO
  const [barOpen, setBarOpen] = useState(false);
  const [settled, setSettled] = useState(null); // 终态结果 {phase, msg}
  const [notice, setNotice] = useState("");
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const navigate = useNavigate();
  const sessionIdRef = useRef(newSessionId());
  const halfRef = useRef(null);
  halfRef.current = half;
  const barOpenRef = useRef(false);
  barOpenRef.current = barOpen;

  useEffect(() => {
    api.groups().then((g) => {
      setGroups(g);
      if (g[0]) setGid(g[0].id);
    });
    // 重连即恢复：把上一个前端会话未提交而留下的 confirming 孤儿按档了结。
    api
      .halfRecover(sessionIdRef.current)
      .then((r) => {
        if (r && r.count > 0) {
          const desc = r.recovered
            .map((h) => `${h.half_ref}→${h.phase === "cracked" ? "留裂缝" : "退回未冻"}`)
            .join("，");
          setNotice(`重连恢复：已了结 ${r.count} 条未提交半截卷（${desc}）。验收只认此重连后态。`);
        }
      })
      .catch(() => {});
  }, []);

  // 确认条在时的心跳：进程被杀/导航后心跳停止，重连恢复按 TTL 扫孤儿。
  useEffect(() => {
    if (!barOpen || !half || half.phase !== "confirming") return;
    const token = half.token;
    const timer = setInterval(() => {
      api.halfHeartbeat(token, sessionIdRef.current).catch(() => {});
    }, 2000);
    return () => clearInterval(timer);
  }, [barOpen, half]);

  // 路由内导航离开 / 关闭页签：尽力发出断连（keepalive）。
  // 进程被 kill -9 时发不出，由心跳超时 + /半截/恢复 兜底。
  useEffect(() => {
    const sendDisconnect = () => {
      const h = halfRef.current;
      if (barOpenRef.current && h && h.phase === "confirming") {
        try {
          api.halfDisconnect(h.token, { session_id: sessionIdRef.current });
        } catch {
          /* 卸载路径，忽略 */
        }
      }
    };
    const onPageHide = () => sendDisconnect();
    window.addEventListener("pagehide", onPageHide);
    return () => {
      window.removeEventListener("pagehide", onPageHide);
      sendDisconnect();
    };
  }, []);

  const openBar = async () => {
    setErr("");
    setMsg("");
    setSettled(null);
    setBusy(true);
    try {
      const h = await api.halfBegin(gid, {
        session_id: sessionIdRef.current,
        run_id: `${sessionIdRef.current}-${gid}`,
        reason,
      });
      setHalf(h);
      setBarOpen(true);
      setMsg("");
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const doSubmit = async () => {
    if (!half) return;
    setErr("");
    setBusy(true);
    try {
      const r = await api.halfCommit(half.token, sessionIdRef.current);
      setBarOpen(false);
      setHalf(r.half);
      setSettled({
        phase: "committed",
        msg: `${r.half.token} 二次确认已提交：${gid} 整组正式冻结，冻态钉/任务表/事记一致。`,
      });
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const doCancel = async () => {
    if (!half) return;
    setErr("");
    setBusy(true);
    try {
      const h = await api.halfCancel(half.token);
      setBarOpen(false);
      setHalf(h);
      setSettled({ phase: h.phase, msg: `${h.token} 已在确认条取消：整笔半截挂起作废，组保持未冻（void 口）。` });
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  // 演练/真人同路径：不点提交，直接断会话并导航离开确认条。
  const doDisconnectNav = async () => {
    if (!half) return;
    setErr("");
    setBusy(true);
    try {
      const h = await api.halfDisconnect(half.token, { session_id: sessionIdRef.current });
      setBarOpen(false);
      setHalf(h);
      setSettled({
        phase: h.phase,
        msg:
          h.phase === "cracked"
            ? `${h.token} 断会话后按听法留半截冻裂缝（crack 口）：冻态钉读作「半截冻」，可在半截冻窗口核号/合缝。`
            : `${h.token} 断会话后按听法整组退回未冻（void 口）：无挂起成功事记。`,
      });
      navigate(`/half?token=${encodeURIComponent(h.token)}`);
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const token = half?.token || FALLBACK_TOKEN[gid] || "half-frz";
  const trackLabel = half
    ? half.track === "crack"
      ? "留半截裂缝（half_frz_crack）"
      : "整组退回未冻（half_frz_void）"
    : "开启确认条时按听法钉快照";

  return (
    <div className="card">
      <h2>挂起手</h2>
      <p className="muted">
        选组后先弹<span className="half-code">二次确认条</span>，条上钉住本次半截冻号
        <code className="half-code">{token}</code>（甲 half-frz-jia / 乙 half-frz-yi，口对调时号随组对调）。
        不点提交直接断会话导航，只认两档之一：回未冻或留半截裂缝，两档不串。
      </p>
      {notice && <p className="okmsg" data-testid="freeze-recover-notice">{notice}</p>}
      <div className="row">
        <select
          value={gid}
          onChange={(e) => setGid(e.target.value)}
          data-testid="freeze-group-select"
        >
          {groups.map((g) => (
            <option key={g.id} value={g.id}>
              {g.name}（{g.id}）
            </option>
          ))}
        </select>
        <input
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          placeholder="原因"
          data-testid="freeze-reason-input"
        />
        <button
          type="button"
          onClick={openBar}
          disabled={busy}
          data-testid="freeze-open-confirm-btn"
        >
          挂起整组（弹二次确认）
        </button>
      </div>

      {barOpen && half && (
        <section
          className="confirm-bar"
          data-testid={`${half.token}-confirm-bar`}
          aria-label={`${half.token} 二次确认条`}
        >
          <div className="confirm-bar-head">
            <span className="confirm-title">二次确认 · 整组挂起</span>
            <code className="half-code" data-testid={`${half.token}-code`}>
              {half.token}
            </code>
            <span className={`tag ${half.track === "crack" ? "bad" : "ok"}`} data-testid={`${half.token}-track-badge`}>
              断会话档：{trackLabel}
            </span>
          </div>
          <p className="muted confirm-hint">
            确认提交才会把冻态钉钉成「冻结」、任务表全部置「冻结」并写挂起成功事记。
            若不提交就断开会话/导航走开：回卷档整组退回干净未冻且无成功事记；留裂档冻态钉显示「半截冻」，
            {half.evidence_file ? "" : ""}重连后凭 {half.half_ref} 在半截冻窗口合缝。
          </p>
          <div className="row confirm-actions">
            <button
              type="button"
              className="btn-primary"
              onClick={doSubmit}
              disabled={busy}
              data-testid={`${half.token}-confirm-submit`}
            >
              确认提交挂起
            </button>
            <button
              type="button"
              onClick={doCancel}
              disabled={busy}
              data-testid={`${half.token}-confirm-cancel`}
            >
              取消（作废此半笔）
            </button>
            <button
              type="button"
              className="btn-warn"
              onClick={doDisconnectNav}
              disabled={busy}
              data-testid={`${half.token}-disconnect-nav`}
            >
              不点提交·断会话导航走开
            </button>
            <Link
              to={`/half?token=${encodeURIComponent(half.token)}`}
              className="half-window-link"
              data-testid={`${half.token}-half-window-entry`}
            >
              半截冻窗口 →
            </Link>
          </div>
        </section>
      )}

      {settled && (
        <div
          className={`settle-box ${settled.phase === "cracked" ? "settle-crack" : "settle-void"}`}
          data-testid={`${token}-settled-${settled.phase}`}
        >
          <p>{settled.msg}</p>
          <div className="row">
            <Link to={`/half?token=${encodeURIComponent(token)}`} className="half-window-link">
              去半截冻窗口核对 {token}
            </Link>
            <button type="button" onClick={() => { setSettled(null); setHalf(null); }}>
              再发起一次
            </button>
          </div>
        </div>
      )}

      {msg && !barOpen && !settled && <p className="okmsg">{msg}</p>}
      {err && <p className="err" data-testid="freeze-action-error">{err}</p>}
    </div>
  );
}
