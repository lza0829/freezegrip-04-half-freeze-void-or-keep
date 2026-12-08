import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api";

const PHASE_LABEL = {
  confirming: "确认中·未提交",
  voided: "已回卷·未冻",
  cracked: "留裂缝·半截冻",
  committed: "已提交·整冻",
};

export default function HalfRollback() {
  const [pol, setPol] = useState(null);
  const [list, setList] = useState([]);
  const [evidence, setEvidence] = useState({ void: [], crack: [] });
  const [cfg, setCfg] = useState(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [busyToken, setBusyToken] = useState("");
  const [params] = useSearchParams();
  const focusToken = params.get("token") || "";

  const load = useCallback(async () => {
    try {
      const [p, l, e, c] = await Promise.all([
        api.policy(),
        api.halfList(),
        api.halfEvidence().catch(() => ({ void: [], crack: [] })),
        api.halfConfig().catch(() => null),
      ]);
      setPol(p);
      setList(l);
      setEvidence(e);
      setCfg(c);
      setErr("");
    } catch (e) {
      setErr(e.message);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const recover = async () => {
    setErr("");
    setMsg("");
    try {
      const r = await api.halfRecover("half-window-ui");
      setMsg(`重连恢复完成：了结 ${r.count} 条孤儿半截卷。`);
      await load();
    } catch (e) {
      setErr(e.message);
    }
  };

  const act = async (token, kind, attempt = null) => {
    setErr("");
    setMsg("");
    setBusyToken(`${token}:${kind}:${attempt ?? "latest"}`);
    try {
      if (kind === "commit") await api.halfCommit(token);
      if (kind === "cancel") await api.halfCancel(token);
      if (kind === "seal-commit") await api.halfSealCommit(token, attempt);
      if (kind === "seal-void") await api.halfSealVoid(token, attempt);
      setMsg(`${token}#a${attempt ?? "?"} 操作完成（${kind}）。`);
      await load();
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusyToken("");
    }
  };

  return (
    <div className="card">
      <h2>半截冻窗口 <span className="sub-h2">半截回卷 · 断会话恢复</span></h2>
      <p className="muted">
        挂起手二次确认条未提交就断会话后，这里是两档恢复的共同入口。听法钉当前
        {pol ? (
          pol.half_freeze_rollback ? (
            <strong className="ok-text">「半截挂起回卷」开启 → 断会话整组退回未冻，落 <code>half_frz_void/</code></strong>
          ) : (
            <strong className="warn-text">「半截挂起回卷」关闭 → 保留半截冻裂缝，落 <code>half_frz_crack/</code></strong>
          )
        ) : (
          "读取中…"
        )}
        。同一次半截尝试只许进一个口，回未冻与留半截不串。
      </p>
      {cfg && (
        <p className="muted cfg-line" data-testid="half-window-config">
          心跳超时 {cfg.heartbeat_ttl_seconds}s；void 口 <code>{cfg.void_dir}</code>；crack 口 <code>{cfg.crack_dir}</code>
        </p>
      )}
      <div className="row">
        <button type="button" onClick={load} data-testid="half-window-refresh">刷新卷与证据</button>
        <button type="button" className="btn-primary" onClick={recover} data-testid="half-window-recover-btn">
          重连恢复（扫孤儿卷）
        </button>
        <Link to="/freeze" className="half-window-link">回挂起手发起 →</Link>
        <Link to="/verify" className="half-window-link">去冻组合缝 →</Link>
      </div>
      {msg && <p className="okmsg" data-testid="half-window-msg">{msg}</p>}
      {err && <p className="err">{err}</p>}

      <h3 className="section-title">半截卷（half-frz 号可核）</h3>
      <table data-testid="half-records-table">
        <thead>
          <tr>
            <th>半截号</th>
            <th>组</th>
            <th>阶段</th>
            <th>档位</th>
            <th>证据</th>
            <th>说明 / 续办</th>
          </tr>
        </thead>
        <tbody>
          {list.length === 0 && (
            <tr><td colSpan={6} className="muted">尚无半截卷。去挂起手对甲或乙弹二次确认，但不提交。</td></tr>
          )}
          {list.map((h) => (
            <tr
              key={h.id}
              data-testid={`half-row-${h.token}-a${h.attempt}`}
              className={focusToken === h.token ? "row-focus" : ""}
            >
              <td>
                <code className="half-code">{h.token}</code>
                <span className="tag">{h.half_ref}</span>
              </td>
              <td>{h.group_id}</td>
              <td>
                <span className={`tag phase-${h.phase}`} data-testid={`half-phase-${h.token}-${h.phase}`}>
                  {PHASE_LABEL[h.phase] || h.phase}
                </span>
              </td>
              <td>{h.track === "crack" ? "留半截" : "回卷"}</td>
              <td className="evidence-cell">{h.evidence_file ? <code>{h.evidence_file}</code> : "—"}</td>
              <td>
                <div className="half-detail">{h.detail || "—"}</div>
                <div className="row half-actions">
                  {h.phase === "confirming" && (
                    <>
                      <button
                        type="button"
                        disabled={!!busyToken}
                        onClick={() => act(h.token, "commit")}
                        data-testid={`${h.token}-window-commit`}
                      >
                        续提提交
                      </button>
                      <button
                        type="button"
                        disabled={!!busyToken}
                        onClick={() => act(h.token, "cancel")}
                        data-testid={`${h.token}-window-cancel`}
                      >
                        取消回卷
                      </button>
                    </>
                  )}
                  {h.phase === "cracked" && (
                    <>
                      <button
                        type="button"
                        className="btn-primary"
                        disabled={!!busyToken}
                        onClick={() => act(h.token, "seal-commit", h.attempt)}
                        data-testid={`${h.token}-seal-commit-a${h.attempt}`}
                      >
                        续提合缝（正式冻结）
                      </button>
                      <button
                        type="button"
                        className="btn-warn"
                        disabled={!!busyToken}
                        onClick={() => act(h.token, "seal-void", h.attempt)}
                        data-testid={`${h.token}-seal-void-a${h.attempt}`}
                      >
                        回卷销缝（退未冻）
                      </button>
                    </>
                  )}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <div className="mouth-grid">
        <section className="mouth mouth-void" data-testid="half-mouth-void">
          <h3>half_frz_void/ · 回未冻档</h3>
          {evidence.void.length === 0 && <p className="muted">空：尚无回卷证据。</p>}
          <ul>
            {evidence.void.slice(0, 12).map((e) => (
              <li key={e.file} data-testid={`void-evidence-${e.file}`}>
                <code>{e.file}</code>
                {e.payload && (
                  <span className="muted">
                    {" "}
                    {e.payload.token}#{e.payload.attempt} · {e.payload.group_id} · {e.payload.disposition}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </section>
        <section className="mouth mouth-crack" data-testid="half-mouth-crack">
          <h3>half_frz_crack/ · 留半截档</h3>
          {evidence.crack.length === 0 && <p className="muted">空：尚无裂缝证据。</p>}
          <ul>
            {evidence.crack.slice(0, 12).map((e) => (
              <li key={e.file} data-testid={`crack-evidence-${e.file}`}>
                <code>{e.file}</code>
                {e.payload && (
                  <span className="muted">
                    {" "}
                    {e.payload.token}#{e.payload.attempt} · {e.payload.group_id} · {e.payload.disposition}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  );
}
