import { api } from "../api";
import { Transcript } from "../components/Transcript";
import { Card, Problem, RiskBadge, Skeleton, StatTile } from "../components/ui";
import { dateTime, minutes, signed, title } from "../format";
import { useAsync } from "../useAsync";

export function ConversationPage({ id }: { id: string }) {
  const { data: c, error, retry } = useAsync(() => api.conversation(id), [id]);
  if (error) return <Problem message={error} retry={retry} />;
  if (!c) return <Skeleton height={480} />;
  return (
    <div className="page">
      <a href="#/conversations" className="back">← All conversations</a>
      <div className="page-head"><div><h1>{c.customer}</h1>
        <p className="muted">{c.agent} · {title(c.channel)} · {minutes(c.duration_s)} · {dateTime(c.started_at)}</p></div>
        {c.churn_risk && <RiskBadge risk={c.churn_risk} />}</div>
      {c.status === "done" ? (
        <><div className="tiles three">
          <StatTile label="Intent" value={title(c.intent ?? "–")} />
          <StatTile label="Customer sentiment" value={signed(c.sentiment)} hint="from −1 to +1" />
          <StatTile label="Agent quality" value={String(c.quality_score)} hint="out of 100" /></div>
          <Card title="Next step"><p>{c.next_action}</p><p className="muted">{c.summary}</p></Card></>
      ) : <div className="empty"><p>{c.status === "failed" ? "The analysis failed after several attempts." : "This conversation is waiting to be analyzed."}</p>
        <button type="button" onClick={retry}>Check again</button></div>}
      <Card title="Transcript" note={c.model ? `Marked quotes are word for word. Analyzed by ${c.model}.` : undefined}>
        <Transcript text={c.transcript} signals={c.signals} /></Card>
    </div>
  );
}
