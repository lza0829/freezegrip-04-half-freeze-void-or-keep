async function req(path, opts = {}) {
  const res = await fetch(`/api${path}`, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { detail: text };
  }
  if (!res.ok) {
    const msg = (data && (data.detail || data.message)) || res.statusText;
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data;
}

export const api = {
  groups: () => req("/组"),
  tasks: (group_id) =>
    req(group_id ? `/任务?group_id=${encodeURIComponent(group_id)}` : "/任务"),
  freezeStates: () => req("/冻态"),
  policy: () => req("/策略"),
  savePolicy: (body) => req("/策略", { method: "PUT", body: JSON.stringify(body) }),
  freeze: (id, reason = "") =>
    req(`/组/${id}/挂起`, { method: "POST", body: JSON.stringify({ reason }) }),
  thaw: (id) => req(`/组/${id}/解冻`, { method: "POST" }),
  signal: (id, body) =>
    req(`/组/${id}/信号`, { method: "POST", body: JSON.stringify(body) }),
  write: (id, body) =>
    req(`/组/${id}/在途写`, { method: "POST", body: JSON.stringify(body) }),
  signals: (group_id) =>
    req(group_id ? `/信号?group_id=${encodeURIComponent(group_id)}` : "/信号"),
  writes: (group_id) =>
    req(group_id ? `/在途写?group_id=${encodeURIComponent(group_id)}` : "/在途写"),
  events: () => req("/事记"),
  verify: () => req("/合缝"),
  health: () => req("/健康"),
  halfConfig: () => req("/半截/配置"),
  halfList: () => req("/半截"),
  halfEvidence: () => req("/半截/证据"),
  halfGet: (token, attempt) =>
    req(`/半截/${encodeURIComponent(token)}${attempt ? `?attempt=${attempt}` : ""}`),
  halfBegin: (groupId, body) =>
    req(`/组/${groupId}/半截开启`, { method: "POST", body: JSON.stringify(body || {}) }),
  halfHeartbeat: (token, sessionId) =>
    req(`/半截/${encodeURIComponent(token)}/心跳`, {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId || "" }),
    }),
  halfDisconnect: (token, body) =>
    req(`/半截/${encodeURIComponent(token)}/断连`, {
      method: "POST",
      body: JSON.stringify(body || {}),
      keepalive: true,
    }),
  halfCommit: (token, sessionId) =>
    req(`/半截/${encodeURIComponent(token)}/提交`, {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId || "" }),
    }),
  halfCancel: (token) =>
    req(`/半截/${encodeURIComponent(token)}/取消`, { method: "POST" }),
  halfRecover: (sessionId) =>
    req("/半截/恢复", {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId || "" }),
    }),
  halfSealCommit: (token, attempt) =>
    req(`/半截/${encodeURIComponent(token)}/续冻`, {
      method: "POST",
      body: JSON.stringify(attempt ? { attempt } : {}),
    }),
  halfSealVoid: (token, attempt) =>
    req(`/半截/${encodeURIComponent(token)}/销缝`, {
      method: "POST",
      body: JSON.stringify(attempt ? { attempt } : {}),
    }),
};
