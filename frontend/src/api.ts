import type { ConversationDetail, Dashboard, Filters, NewConversation, Page, Session } from "./types";

export const DEMO = import.meta.env.VITE_DEMO === "1";
const BASE = import.meta.env.VITE_API_URL ?? "http://localhost:8080";
const KEY = "earshot.session";

export class ApiError extends Error {
  constructor(readonly status: number, message: string) { super(message); }
}

export function loadSession(): Session | null {
  if (DEMO) return { token: "", name: "Demo Manager", role: "manager", tenant: "Demo Telecom" };
  try { return JSON.parse(sessionStorage.getItem(KEY) ?? "null") as Session | null; } catch { return null; }
}
export function saveSession(s: Session | null): void {
  if (s) sessionStorage.setItem(KEY, JSON.stringify(s)); else sessionStorage.removeItem(KEY);
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = loadSession()?.token;
  let response: Response;
  try {
    response = await fetch(BASE + path, {
      ...init,
      headers: { "content-type": "application/json", ...(token ? { authorization: `Bearer ${token}` } : {}) },
    });
  } catch {
    throw new ApiError(0, "Can't reach the server. Check your connection and try again.");
  }
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    throw new ApiError(response.status, typeof body?.detail === "string" ? body.detail
      : response.status === 422 ? "Some fields are not valid. Check them and try again."
      : "Something went wrong. Try again.");
  }
  return (await response.json()) as T;
}

interface DemoData { dashboard: Record<string, Dashboard>; conversations: Page["items"]; details: Record<string, ConversationDetail> }
const demo = () => import("./demo/data.json").then((m) => m.default as unknown as DemoData);

export const api = {
  login: (email: string, password: string) =>
    call<Session>("/v1/auth/login", { method: "POST", body: JSON.stringify({ email, password }) }),

  dashboard: async (days: number): Promise<Dashboard> =>
    DEMO ? (await demo()).dashboard[String(days)]! : call(`/v1/dashboard?days=${days}`),

  conversations: async (filters: Filters, cursor?: string): Promise<Page> => {
    if (DEMO) {
      const items = (await demo()).conversations.filter((c) =>
        (!filters.channel || c.channel === filters.channel) && (!filters.churn_risk || c.churn_risk === filters.churn_risk));
      return { items, next_cursor: null };
    }
    const query = new URLSearchParams({ limit: "25", ...filters, ...(cursor ? { cursor } : {}) });
    return call(`/v1/conversations?${query}`);
  },

  conversation: async (id: string): Promise<ConversationDetail> => {
    if (!DEMO) return call(`/v1/conversations/${encodeURIComponent(id)}`);
    const found = (await demo()).details[id];
    if (!found) throw new ApiError(404, "Conversation not found");
    return found;
  },

  upload: (body: NewConversation) =>
    call<{ id: string; created: boolean }>("/v1/conversations", { method: "POST", body: JSON.stringify(body) }),
};
