/** Typed fetch client. Talks only to the real backend; there are no mocked responses here. */
import type {
  AgentMeSubmit, AgentRun, AgentStatus, AgentSubmit, Citizen, CitizenEvent, CitizenState, Evaluation, Health, Page, SchemeDetail, SchemeQuery,
  ChatLanguage, ChatReply, ChatStatus, EligibilityChatResponse, RagAnswer, SchemeStats, SchemeSummary, Source, TokenResponse, Transition, User,
} from "@/types/api";

const BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "";
const TOKEN_KEY = "atw.token";

// sessionStorage: cleared when the tab closes. (Trade-off: any XSS could read it; there is no
// user-generated HTML rendered anywhere in this app, and an httpOnly-cookie flow is a later hardening step.)
export const tokenStore = {
  get: () => sessionStorage.getItem(TOKEN_KEY),
  set: (t: string) => sessionStorage.setItem(TOKEN_KEY, t),
  clear: () => sessionStorage.removeItem(TOKEN_KEY),
};

export const UNAUTHORIZED_EVENT = "atw:unauthorized";

export class ApiError extends Error {
  constructor(public status: number, message: string, public kind: "network" | "http" = "http") {
    super(message);
    this.name = "ApiError";
  }
}

/** Turn FastAPI's `detail` (string | validation array) into one readable message. */
function detailToMessage(detail: unknown, fallback: string): string {
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object" && !Array.isArray(detail) && "message" in detail) {
    // structured errors from the temporal engine: { message, errors: [{ code, message }] }
    const d = detail as { message: unknown; errors?: { message?: unknown }[] };
    const extra = (d.errors ?? []).map((e) => (typeof e.message === "string" ? e.message : "")).filter(Boolean);
    return [String(d.message), ...extra].join(": ");
  }
  if (Array.isArray(detail)) {
    return detail
      .map((d) => (d && typeof d === "object" && "msg" in d ? String((d as { msg: unknown }).msg) : ""))
      .filter(Boolean)
      .join("; ") || fallback;
  }
  return fallback;
}

async function request<T>(path: string, init: RequestInit & { query?: Record<string, unknown> } = {}): Promise<T> {
  const { query, ...rest } = init;
  const qs = new URLSearchParams();
  Object.entries(query ?? {}).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") qs.set(k, String(v));
  });
  const url = `${BASE}${path}${qs.size ? `?${qs}` : ""}`;
  const headers = new Headers(rest.headers);
  const token = tokenStore.get();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (rest.body) headers.set("Content-Type", "application/json");

  let res: Response;
  try {
    res = await fetch(url, { ...rest, headers });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Check that the backend is running.", "network");
  }
  if (!res.ok) {
    let detail: unknown;
    try { detail = (await res.json()).detail; } catch { /* non-JSON error body */ }
    if (res.status === 401 && token) {
      tokenStore.clear();
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
    }
    const fallback = res.status >= 500 ? "The server hit an error. Please try again." : `Request failed (${res.status})`;
    throw new ApiError(res.status, detailToMessage(detail, fallback));
  }
  return (await res.json()) as T;
}

export const api = {
  health: () => request<Health>("/api/health"),
  myCitizen: () => request<Citizen>("/api/citizens/me"),
  registerCitizen: (b: { email: string; password: string; display_name: string; attributes: Record<string, unknown> }) =>
    request<TokenResponse>("/api/auth/register", { method: "POST", body: JSON.stringify(b) }),
  login: (email: string, password: string) =>
    request<TokenResponse>("/api/auth/login", { method: "POST", body: JSON.stringify({ email, password }) }),
  me: () => request<User>("/api/auth/me"),
  schemes: (q: SchemeQuery) => request<Page<SchemeSummary>>("/api/schemes", { query: { ...q } }),
  scheme: (code: string) => request<SchemeDetail>(`/api/schemes/${encodeURIComponent(code)}`),
  schemeStats: (dataOrigin?: string) =>
    request<SchemeStats>("/api/schemes/stats", { query: { data_origin: dataOrigin } }),
  citizens: () => request<Citizen[]>("/api/citizens"),
  citizen: (id: string) => request<Citizen>(`/api/citizens/${id}`),
  citizenStates: (id: string) => request<CitizenState[]>(`/api/citizens/${id}/states`),
  citizenEvents: (id: string) => request<CitizenEvent[]>(`/api/citizens/${id}/events`),
  citizenEvaluations: (id: string) => request<Evaluation[]>(`/api/citizens/${id}/evaluations`),
  agentStatus: () => request<AgentStatus>("/api/agent/status"),
  agentSubmit: (b: AgentSubmit) => request<AgentRun>("/api/agent/events", { method: "POST", body: JSON.stringify(b) }),
  agentSubmitMe: (b: AgentMeSubmit) => request<AgentRun>("/api/agent/me/events", { method: "POST", body: JSON.stringify(b) }),
  agentClarify: (id: string, b: { text?: string; effective_at?: string; ignore_unsupported?: boolean }) =>
    request<AgentRun>(`/api/agent/runs/${id}/clarify`, { method: "POST", body: JSON.stringify(b) }),
  agentConfirm: (id: string) => request<AgentRun>(`/api/agent/runs/${id}/confirm`, { method: "POST" }),
  agentReject: (id: string) => request<AgentRun>(`/api/agent/runs/${id}/reject`, { method: "POST" }),
  ragAsk: (b: { question: string; scheme_code?: string; verified_only?: boolean }) =>
    request<RagAnswer>("/api/rag/ask", { method: "POST", body: JSON.stringify(b) }),
  citizenTransitions: (id: string) => request<Transition[]>(`/api/citizens/${id}/transitions`),
  updateSchemeReview: (code: string, status: import("@/types/api").ReviewStatus, note: string) =>
    request<SchemeSummary>(`/api/schemes/${encodeURIComponent(code)}/review-status`, { method: "PATCH", body: JSON.stringify({ status, note: note || null }) }),
  updateRuleReview: (code: string, version: number, status: import("@/types/api").ReviewStatus) =>
    request<import("@/types/api").Rule>(`/api/schemes/${encodeURIComponent(code)}/rules/${version}/review-status`, { method: "PATCH", body: JSON.stringify({ status }) }),
  updateSource: (id: string, verification_status: import("@/types/api").ReviewStatus, supporting_passage: string) =>
    request<Source>(`/api/schemes/sources/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify({ verification_status, supporting_passage: supporting_passage || null }) }),
  attributeDependencies: (attribute: string) => request<import("@/types/api").AttributeDependencies>(`/api/dependencies/${encodeURIComponent(attribute)}`),
  dependencyCoverage: () => request<Record<string, unknown>>("/api/dependency-coverage"),
  researchExperiments: () => request<Array<{ experiment_id: string; name: string; description: string; created_at: string; config: any }>>("/api/research/experiments"),
  runResearchExperiment: (config: { seed: number; profiles: number; schemes: number; events_per_profile: number; dependency_coverage: number; runs: number }) =>
    request<{ experiment_id: string; name: string; config: any; metrics: Array<{ metric_name: string; metric_value: number; details: any }> }>("/api/research/experiments", { method: "POST", body: JSON.stringify(config) }),
  researchExperiment: (id: string) => request<{ experiment_id: string; name: string; description: string; created_at: string; config: any; metrics: Array<{ metric_name: string; metric_value: number; details: any; run_label: string; is_synthetic_data: boolean }> }>(`/api/research/experiments/${encodeURIComponent(id)}`),
  agentRuns: (citizenId: string) => request<AgentRun[]>("/api/agent/runs", { query: { citizen_id: citizenId } }),
  chatSend: (b: { message: string; conversation_id?: string | null; answers?: Record<string, unknown>; language?: ChatLanguage }) =>
    request<ChatReply>("/api/chat/messages", { method: "POST", body: JSON.stringify(b) }),
  chatConfirm: (runId: string, b: { conversation_id?: string | null; language?: ChatLanguage }) =>
    request<ChatReply>(`/api/chat/runs/${runId}/confirm`, { method: "POST", body: JSON.stringify(b) }),
  chatReject: (runId: string, b: { conversation_id?: string | null; language?: ChatLanguage }) =>
    request<ChatReply>(`/api/chat/runs/${runId}/reject`, { method: "POST", body: JSON.stringify(b) }),
  chatStatus: () => request<ChatStatus>("/api/chat/status"),
  eligibilityChat: (b: { question: string; answers?: Record<string, unknown> }) =>
    request<EligibilityChatResponse>("/api/eligibility/me", { method: "POST", body: JSON.stringify(b) }),
};
