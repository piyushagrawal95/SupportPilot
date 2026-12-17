const API_BASE =
  import.meta.env.VITE_API_URL ||
  (typeof window !== "undefined" && !["localhost", "127.0.0.1"].includes(window.location.hostname)
    ? "https://supportpilot-d9v2.onrender.com"
    : "http://localhost:8001");

export function getToken() {
  try {
    return sessionStorage.getItem("supportpilot_token");
  } catch {
    return null;
  }
}

export function setToken(token) {
  try {
    localStorage.removeItem("supportpilot_token");
    if (token) {
      sessionStorage.setItem("supportpilot_token", token);
    } else {
      sessionStorage.removeItem("supportpilot_token");
    }
  } catch {
    // Ignore storage unavailability
  }
}

export async function apiRequest(endpoint, options = {}) {
  const token = getToken();
  const headers = {
    "Content-Type": "application/json",
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...options.headers,
  };

  const method = (options.method || "GET").toUpperCase();
  const canRetry = method === "GET";
  let res;

  for (let attempt = 0; attempt < (canRetry ? 2 : 1); attempt++) {
    const controller = new AbortController();
    const timeoutMs = options.timeoutMs ?? 60000;
    const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
    try {
      res = await fetch(`${API_BASE}${endpoint}`, {
        credentials: "include",
        ...options,
        headers,
        signal: options.signal || controller.signal,
      });
      if (canRetry && attempt === 0 && [502, 503, 504].includes(res.status)) {
        await new Promise((r) => setTimeout(r, 1500));
        continue;
      }
      break;
    } catch (err) {
      if (err.name === "AbortError") {
        throw new Error("Server timed out while responding. It may still be waking up — please wait a moment and try again.");
      }
      if (canRetry && attempt === 0) {
        await new Promise((r) => setTimeout(r, 1500));
        continue;
      }
      throw new Error("SupportPilot backend is waking up or temporarily unreachable. Please try again in a moment.");
    } finally {
      clearTimeout(timeoutId);
    }
  }

  if (res.status === 401 && !endpoint.includes("/auth/login")) {
    setToken(null);
    window.dispatchEvent(new CustomEvent("supportpilot_auth_expired"));
  }

  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const errorMsg = Array.isArray(data.detail)?data.detail.map((d)=>d.msg || JSON.stringify(d)).join(";"):(typeof data.detail==="string"?data.detail:`Request failed with status ${res.status}`);
    const err = new Error(errorMsg);
    err.status = res.status;
    err.data = data;
    throw err;
  }

  return data;
}

export const api = {
  // Auth
  login: (email, password) => apiRequest("/api/auth/login", { method: "POST", body: JSON.stringify({ email, password }) }),
  logout: () => apiRequest("/api/auth/logout", { method: "POST" }),
  logoutAll: () => apiRequest("/api/auth/logout-all", { method: "POST" }),
  changePassword: (current_password, new_password) =>
    apiRequest("/api/auth/change-password", { method: "POST", body: JSON.stringify({ current_password, new_password }) }),
  registerAdmin: (name, email, password) =>
    apiRequest("/api/auth/register-admin", { method: "POST", body: JSON.stringify({ name, email, password }) }),
  registerStaff: (name, email, password, invite_token) =>
    apiRequest("/api/auth/register-staff", {
      method: "POST",
      body: JSON.stringify({ name, email, password, invite_token }),
    }),
  requestRoleUpgrade: (requested_role, reason) =>
    apiRequest("/api/auth/role-request", { method: "POST", body: JSON.stringify({ requested_role, reason }) }),
  getMyRoleRequests: () => apiRequest("/api/auth/my-role-requests"),
  getMe: () => apiRequest("/api/auth/me"),
  setAvailability: (availability) => apiRequest("/api/auth/availability", { method: "POST", body: JSON.stringify({ availability }) }),
  forgotPassword: (email) => apiRequest("/api/auth/forgot-password", { method: "POST", body: JSON.stringify({ email }) }),
  resetPassword: (token, password) => apiRequest("/api/auth/reset-password", { method: "POST", body: JSON.stringify({ token, new_password:password }) }),
  heartbeat: () => apiRequest("/api/auth/me").catch(() => null),

  // Overview
  getOverview: (range = "today") => apiRequest(`/api/overview?range=${encodeURIComponent(range)}`),

  // Tickets
  getTickets: (params = {}) => {
    const query = new URLSearchParams(params).toString();
    return apiRequest(`/api/tickets${query ? `?${query}` : ""}`);
  },
  getTicket: (id) => apiRequest(`/api/tickets/${id}`),
  replyTicket: (id, message, new_status) =>
    apiRequest(`/api/tickets/${id}/reply`, { method: "POST", body: JSON.stringify({ message, new_status }) }),
  takeoverTicket: (id) => apiRequest(`/api/tickets/${id}/takeover`, { method: "POST" }),
  updateTicketStatus: (id, status) =>
    apiRequest(`/api/tickets/${id}/status`, { method: "POST", body: JSON.stringify({ status }) }),
  flagTicketWrong: (id, reason) =>
    apiRequest(`/api/tickets/${id}/flag-wrong`, { method: "POST", body: JSON.stringify({ reason }) }),

  // Live Queue & Chat
  getLiveQueue: () => apiRequest("/api/live/queue"),
  getMyLiveChats:() => apiRequest("/api/live/mine"),
  getAllActiveLiveChats: () => apiRequest("/api/live/all"),
  acceptLiveChat: (ticket_id) => apiRequest(`/api/live/${ticket_id}/accept`, { method: "POST" }),
  releaseLiveChat: (ticket_id) => apiRequest(`/api/live/${ticket_id}/release`, { method: "POST" }),
  getLiveMessages: (ticket_id, after_id = 0) => apiRequest(`/api/live/${ticket_id}/messages?after_id=${after_id}`),
  sendLiveMessage: (ticket_id, message) =>
    apiRequest(`/api/live/${ticket_id}/send`, { method: "POST", body: JSON.stringify({ message }) }),

  // Approvals
  getApprovals: (status = "pending") => apiRequest(`/api/approvals?status=${status}`),
  getApproval: (id) => apiRequest(`/api/approvals/${id}`),
  getApprovalByToken: (token) => apiRequest(`/api/approvals/token/${token}`),
  decideApprovalByToken: (token, decision, reason, approver_email = null) =>
    apiRequest(`/api/approvals/token/${token}/decide`, {
      method: "POST",
      body: JSON.stringify({ decision, reason, approver_email }),
    }),
  decideApproval: (id, decision, reason) =>
    apiRequest(`/api/approvals/${id}/decide`, { method: "POST", body: JSON.stringify({ decision, reason }) }),

  // Activity Log
  getActivity: (params = {}) => {
    const query = new URLSearchParams(params).toString();
    return apiRequest(`/api/activity${query ? `?${query}` : ""}`);
  },

  // Performance
  getPerformance: (range = "all") => apiRequest(`/api/performance?range=${encodeURIComponent(range)}`),

  // Settings
  getSettings: () => apiRequest("/api/settings"),
  updateSettings: (settings) => apiRequest("/api/settings", { method: "PUT", body: JSON.stringify(settings) }),
  addTeamMember: (member) => apiRequest("/api/settings/team", { method: "POST", body: JSON.stringify(member) }),
  updateTeamMember: (id, member) => apiRequest(`/api/settings/team/${id}`, { method: "PUT", body: JSON.stringify(member) }),
  deleteTeamMember: (id) => apiRequest(`/api/settings/team/${id}`, { method: "DELETE" }),

  // Users & Staff Management (Admin)
  getUsersOverview: (search) => apiRequest(`/api/users/overview${search ? `?search=${encodeURIComponent(search)}` : ""}`),
  getCustomerDetails: (id) => apiRequest(`/api/users/customers/${id}`),
  updateStaffRole: (id, role) => apiRequest(`/api/users/staff/${id}/role`, { method: "PUT", body: JSON.stringify({ role }) }),
  deleteStaffUser: (id) => apiRequest(`/api/users/staff/${id}`, { method: "DELETE" }),
  deleteCustomer: (id) => apiRequest(`/api/users/customers/${id}`, { method: "DELETE" }),
  decideRoleRequest: (id, decision) => apiRequest(`/api/users/role-requests/${id}/decide`, { method: "POST", body: JSON.stringify({ decision }) }),
  getStaffInvitations: () => apiRequest("/api/users/invitations"),
  createStaffInvitation: (email, role = "agent", expires_hours = 48) =>
    apiRequest("/api/users/invitations", {
      method: "POST",
      body: JSON.stringify({ email, role, expires_hours }),
    }),
  revokeStaffInvitation: (id) => apiRequest(`/api/users/invitations/${id}`, { method: "DELETE" }),

  // Security Monitoring & Immutable Audit Logs
  getAuditLogs: (params = {}) => {
    const query = new URLSearchParams(params).toString();
    return apiRequest(`/api/security/audit-logs${query ? `?${query}` : ""}`);
  },
  getSecurityAlerts: (status = "all") => apiRequest(`/api/security/alerts?status=${encodeURIComponent(status)}`),
  resolveSecurityAlert: (id, status, resolution_note) =>
    apiRequest(`/api/security/alerts/${id}/resolve`, {
      method: "POST",
      body: JSON.stringify({ status, resolution_note }),
    }),
  getSystemHealth: () => apiRequest("/api/security/health"),

  // Test Suite & Decision Log
  runTests: () => apiRequest("/api/tests/run"),
  getTestCases: () => apiRequest("/api/tests/cases"),
  getDecisionLog: () => apiRequest("/api/decision-log"),

  // LLM-as-a-Judge & Live Testing Dashboard
  getEvaluationCatalog: () => apiRequest("/api/evaluation/catalog"),
  getEvaluationSummary: () => apiRequest("/api/evaluation/summary"),
  startLiveTestRun: (scope, selected_ids = null, source_run_id = null) =>
    apiRequest("/api/evaluation/runs/start", {
      method: "POST",
      body: JSON.stringify({ scope, selected_ids, source_run_id }),
    }),
  getLiveTestRuns: (limit = 20) => apiRequest(`/api/evaluation/runs?limit=${limit}`),
  getLiveTestRun: (runId) => apiRequest(`/api/evaluation/runs/${runId}`),
  cancelLiveTestRun: (runId) =>
    apiRequest(`/api/evaluation/runs/${runId}/cancel`, { method: "POST" }),
  getLiveTestStreamUrl: (runId) => `${API_BASE}/api/evaluation/runs/${runId}/stream`,
  getOfflineScenarios: () => apiRequest("/api/evaluation/offline/scenarios"),
  runOfflineEvaluation: (use_live_judge = false, persist = true, offset = 0, limit = null) =>
    apiRequest("/api/evaluation/offline/run", {
      method: "POST",
      timeoutMs: 180000,
      body: JSON.stringify({ use_live_judge, persist, offset, limit }),
    }),
  getJudgeEvaluations: (limit = 100) => apiRequest(`/api/evaluation/evaluations?limit=${limit}`),
  calibrateEvaluation: (evalId, human_label, human_notes = "") =>
    apiRequest(`/api/evaluation/evaluations/${evalId}/calibrate`, {
      method: "POST",
      body: JSON.stringify({ human_label, human_notes }),
    }),
  updateJudgeMonitoring: (judge_monitoring_enabled, judge_sample_rate_pct) =>
    apiRequest("/api/evaluation/monitoring", {
      method: "PUT",
      body: JSON.stringify({ judge_monitoring_enabled, judge_sample_rate_pct }),
    }),
};
