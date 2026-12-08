import { useEffect, useState } from "react";
import { api } from "../api";

const PIN_TAG_CLASS = {
  冻结: "ice",
  半截冻: "bad",
  未冻: "ok",
};

export default function Groups() {
  const [rows, setRows] = useState([]);
  const [err, setErr] = useState("");
  useEffect(() => {
    api.groups().then(setRows).catch((e) => setErr(e.message));
  }, []);
  return (
    <div className="card">
      <h2>组册</h2>
      <table>
        <thead>
          <tr>
            <th>组号</th>
            <th>名称</th>
            <th>任务数</th>
            <th>冻态</th>
            <th>半截号</th>
            <th>备注</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((g) => {
            const pin = g.pin_state || (g.frozen ? "冻结" : "未冻");
            return (
              <tr key={g.id} data-testid={`group-row-${g.id}`}>
                <td>{g.id}</td>
                <td>{g.name}</td>
                <td>{g.task_count}</td>
                <td>
                  <span className={`tag ${PIN_TAG_CLASS[pin] || "ok"}`} data-testid={`group-pin-${g.id}`}>
                    {pin}
                  </span>
                </td>
                <td>
                  {g.half ? <code className="half-code">{g.half.token}</code> : "—"}
                </td>
                <td>{g.note}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {err && <p className="err">{err}</p>}
    </div>
  );
}
