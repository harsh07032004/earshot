import { useEffect, useState } from "react";
import { api } from "../api";
import { Problem, RiskBadge, Skeleton } from "../components/ui";
import { dateTime, minutes, title } from "../format";
import type { Channel, ConversationSummary, Filters, Risk } from "../types";

export function ConversationsPage() {
  const [filters, setFilters] = useState<Filters>({});
  const [items, setItems] = useState<ConversationSummary[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "more">("loading");
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let current = true;
    setState("loading"); setError("");
    api.conversations(filters).then(
      (p) => { if (current) { setItems(p.items); setCursor(p.next_cursor); setState("ready"); } },
      (e: Error) => { if (current) { setError(e.message); setState("ready"); } });
    return () => { current = false; };
  }, [filters, attempt]);

  const more = async () => {
    if (!cursor) return;
    setState("more");
    try {
      const p = await api.conversations(filters, cursor);
      setItems((old) => [...old, ...p.items]); setCursor(p.next_cursor);
    } catch (e) { setError((e as Error).message); }
    setState("ready");
  };

  return (
    <div className="page">
      <div className="page-head"><h1>Conversations</h1>
        <div className="filters">
          <label>Channel <select value={filters.channel ?? ""} onChange={(e) => setFilters({ ...filters, channel: (e.target.value || undefined) as Channel | undefined })}>
            <option value="">All</option><option value="call">Call</option><option value="chat">Chat</option><option value="email">Email</option></select></label>
          <label>Churn risk <select value={filters.churn_risk ?? ""} onChange={(e) => setFilters({ ...filters, churn_risk: (e.target.value || undefined) as Risk | undefined })}>
            <option value="">All</option><option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option></select></label>
        </div>
      </div>
      {error && <Problem message={error} retry={() => setAttempt((n) => n + 1)} />}
      {state === "loading" ? <Skeleton height={420} /> : items.length === 0 && !error ? (
        <div className="empty"><p>No conversations match these filters.</p>
          <button type="button" onClick={() => setFilters({})}>Clear filters</button></div>
      ) : (
        <ul className="feed">{items.map((c) => (
          <li key={c.id}><a href={`#/conversations/${c.id}`}>
            <div className="feed-top"><strong>{c.customer}</strong><span className="muted">{dateTime(c.started_at)}</span></div>
            <p>{c.summary ?? (c.status === "failed" ? "Analysis failed. It can be replayed from the dead-letter topic." : "Waiting to be analyzed…")}</p>
            <div className="feed-meta"><span className="muted">{c.agent} · {title(c.channel)} · {minutes(c.duration_s)}</span>
              {c.churn_risk && c.churn_risk !== "low" && <RiskBadge risk={c.churn_risk} />}</div>
          </a></li>))}</ul>
      )}
      {cursor && <button type="button" className="wide" disabled={state === "more"} onClick={more}>{state === "more" ? "Loading…" : "Show more"}</button>}
    </div>
  );
}
