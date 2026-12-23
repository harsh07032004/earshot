import { useState } from "react";
import { api } from "../api";
import { SignalBars } from "../components/SignalBars";
import { TrendChart } from "../components/TrendChart";
import { Card, Problem, Segmented, Skeleton, StatTile } from "../components/ui";
import { signed } from "../format";
import { useAsync } from "../useAsync";

const RANGES = [7, 30, 90].map((d) => ({ value: d, label: `${d} days` }));

export function DashboardPage() {
  const [days, setDays] = useState(30);
  const { data, error, loading, retry } = useAsync(() => api.dashboard(days), [days]);
  if (error) return <Problem message={error} retry={retry} />;
  return (
    <div className={loading && data ? "page stale" : "page"}>
      <div className="page-head"><h1>Overview</h1><Segmented label="Period" options={RANGES} value={days} onChange={setDays} /></div>
      {!data ? <><Skeleton height={96} /><Skeleton height={280} /><Skeleton height={280} /></> : (
        <>
          <div className="tiles">
            <StatTile label="Conversations" value={data.totals.conversations.toLocaleString("en-IN")} hint={`last ${data.days} days`} />
            <StatTile label="High churn risk" value={String(data.totals.high_churn)}
              hint={data.totals.conversations ? `${Math.round((100 * data.totals.high_churn) / data.totals.conversations)}% of conversations` : undefined} />
            <StatTile label="Customer sentiment" value={signed(data.totals.sentiment)} hint="from −1 to +1" />
            <StatTile label="Agent quality" value={data.totals.quality === null ? "–" : data.totals.quality.toFixed(0)} hint="out of 100" />
          </div>
          <div className="two">
            <Card title="Conversations per day">
              <TrendChart kind="bar" name="Conversations" format={(v) => String(Math.round(v))} points={data.trend.map((t) => ({ day: t.day, value: t.conversations }))} />
            </Card>
            <Card title="Average customer sentiment">
              <TrendChart kind="line" name="Sentiment" domain={[-1, 1]} format={signed} axis={(v) => (v > 0 ? "+1" : v < 0 ? "−1" : "0")} points={data.trend.map((t) => ({ day: t.day, value: t.sentiment }))} />
            </Card>
          </div>
          <Card title="What customers bring up" note="Mentions, on one scale"><SignalBars signals={data.signals} /></Card>
          <Card title="Agent leaderboard" note="Ranked by average quality score">
            <div className="table-scroll"><table>
              <thead><tr><th>Rank</th><th>Agent</th><th className="num">Volume</th><th className="num">Quality</th><th className="num">Sentiment</th></tr></thead>
              <tbody>{data.leaderboard.map((r) => (
                <tr key={r.agent}><td>{r.rank}</td><td>{r.agent}</td><td className="num">{r.conversations}</td><td className="num">{r.quality.toFixed(0)}</td><td className="num">{signed(r.sentiment)}</td></tr>
              ))}</tbody></table></div>
          </Card>
        </>
      )}
    </div>
  );
}
