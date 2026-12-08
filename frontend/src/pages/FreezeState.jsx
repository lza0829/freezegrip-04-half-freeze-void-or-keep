import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";

const PIN_TAG_CLASS = {
  冻结: "ice",
  半截冻: "bad",
  未冻: "ok",
};

export default function FreezeState() {
  const [rows, setRows] = useState([]);
  const [err, setErr] = useState("");
  const load = () => api.freezeStates().then(setRows).catch((e) => setErr(e.message));
  useEffect(() => {
    load();
  }, []);
  return (
    <div className="card">
      <h2>冻态钉</h2>
      <div className="row">
        <button type="button" onClick={load} data-testid="freeze-state-refresh">
          刷新
        </button>
        <Link to="/half" className="half-window-link">半截冻窗口 →</Link>
      </div>
      <table>
        <thead>
          <tr>
            <th>组</th>
            <th>冻态钉（三态）</th>
            <th>半截卷</th>
            <th>自何时</th>
            <th>原因</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const pin = r.pin_state || (r.frozen ? "冻结" : "未冻");
            const h = r.half;
            return (
              <tr key={r.group_id} data-testid={`freeze-state-row-${r.group_id}`}>
                <td>{r.group_id}</td>
                <td>
                  <span
                    className={`tag ${PIN_TAG_CLASS[pin] || "ok"}`}
                    data-testid={`freeze-pin-${r.group_id}`}
                  >
                    {pin}
                  </span>
                  {pin === "半截冻" && (
                    <span className="pin-crack-note" data-testid={`freeze-pin-crack-${r.group_id}`}>
                      裂缝在档，不得读成干净未冻
                    </span>
                  )}
                </td>
                <td>
                  {h ? (
                    <Link
                      to={`/half?token=${encodeURIComponent(h.token)}`}
                      data-testid={`freeze-pin-half-link-${r.group_id}`}
                    >
                      <code className="half-code">{h.token}</code>
                      <span className={`tag phase-${h.phase}`}>{h.phase}</span>
                    </Link>
                  ) : (
                    "—"
                  )}
                </td>
                <td>{r.since || "—"}</td>
                <td>{r.reason || "—"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {err && <p className="err">{err}</p>}
    </div>
  );
}
