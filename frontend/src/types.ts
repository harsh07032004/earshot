export type Channel = "call" | "chat" | "email";
export type Risk = "low" | "medium" | "high";
export type SignalKind = "objection" | "churn" | "buying" | "competitor" | "pain_point" | "compliance";

export interface Session { token: string; name: string; role: "admin" | "manager" | "agent"; tenant: string }

export interface TrendPoint { day: string; conversations: number; sentiment: number | null }
export interface AgentRow { rank: number; agent: string; conversations: number; quality: number; sentiment: number }
export interface SignalCount { kind: SignalKind; label: string; mentions: number }

export interface Dashboard {
  days: number;
  totals: { conversations: number; sentiment: number | null; quality: number | null; high_churn: number };
  trend: TrendPoint[];
  leaderboard: AgentRow[];
  signals: SignalCount[];
}

export interface ConversationSummary {
  id: string; agent: string; customer: string; channel: Channel; started_at: string; duration_s: number;
  status: "queued" | "done" | "failed"; sentiment: number | null; intent: string | null;
  churn_risk: Risk | null; quality_score: number | null; summary: string | null;
}

export interface Signal { kind: SignalKind; label: string; quote: string }
export interface ConversationDetail extends ConversationSummary {
  next_action: string | null; model: string | null; transcript: string; signals: Signal[];
}

export interface Page { items: ConversationSummary[]; next_cursor: string | null }
export interface Filters { channel?: Channel; churn_risk?: Risk }
export interface NewConversation {
  external_id: string; agent: string; customer: string; channel: Channel;
  started_at: string; duration_s: number; transcript: string;
}
