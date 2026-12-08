import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";

const SEAM_LABEL = { 合缝: "一致", 裂缝在档: "裂缝在档", 撕裂: "撕裂" };
const SEAM_CLASS = { 合缝: "ok", 裂缝在档: "bad", 撕裂: "bad" };

export default function Verify() {
  const [v, setV] = useState(null);
  const [err, setErr] = useState("");
  const load = () => api.verify().then(setV).catch((e) => setErr(e.message));
  useEffect(() => {
    load();
  }, []);
  return (
    <div className="card">
      <h2>冻组合缝</h2>
      <div className="row">
        <button type="button" onClick={load} data-testid="verify-refresh">
          重核
        </button>
        <Link to="/half" className="half-window-link">半截冻窗口 →</Link>
      </div>
      {v && (
        <>
          <p>
            合缝结果：
            <span
              className={`tag ${SEAM_CLASS[v.seam] || (v.ok ? "ok" : "bad")}`}
              data-testid="verify-seam-tag"
            >
              {SEAM_LABEL[v.seam] || (v.ok ? "一致" : "撕裂")}
            </span>
            {v.seam === "裂缝在档" && (
              <span className="muted"> 硬状态一致，但存在已登记的未完成挂起裂缝，逐条解释如下。</span>
            )}
          </p>
          {v.issues?.length > 0 && (
            <>
              <h3 className="section-title">硬撕裂（冻态钉与任务表对不上）</h3>
              <ul data-testid="verify-hard-issues">
                {v.issues.map((i) => (
                  <li key={i}>{i}</li>
                ))}
              </ul>
            </>
          )}
          {v.half_cracks?.length > 0 && (
            <>
              <h3 className="section-title">半截裂缝合缝解释（未完成挂起）</h3>
              <ul className="crack-list" data-testid="verify-half-cracks">
                {v.half_cracks.map((c) => (
                  <li key={`${c.token}-${c.attempt}`} className="crack-card" data-testid={`verify-crack-${c.token}`}>
                    <div className="row">
                      <code className="half-code">{c.token}</code>
                      <span className="tag">{c.half_ref}</span>
                      <span className="tag bad">{c.group_id}</span>
                      {c.evidence_file && <code className="muted">{c.evidence_file}</code>}
                      <Link to={`/half?token=${encodeURIComponent(c.token)}`} className="half-window-link">
                        去窗口合缝 →
                      </Link>
                    </div>
                    <p>{c.explanation}</p>
                  </li>
                ))}
              </ul>
            </>
          )}
          {v.ok && (!v.half_cracks || v.half_cracks.length === 0) && (
            <p className="okmsg" data-testid="verify-clean">冻态钉、任务表、半截卷全部合缝，无未完成挂起。</p>
          )}
        </>
      )}
      {err && <p className="err">{err}</p>}
    </div>
  );
}
