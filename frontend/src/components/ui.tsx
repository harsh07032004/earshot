import type { ReactNode } from "react";
import type { Risk } from "../types";

export function Card({ title, note, action, children }: { title: string; note?: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="card">
      <header className="card-head">
        <div><h2>{title}</h2>{note && <p className="muted">{note}</p>}</div>
        {action}
      </header>
      {children}
    </section>
  );
}

export function StatTile({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return <div className="tile"><span className="muted">{label}</span><strong>{value}</strong>{hint && <small className="muted">{hint}</small>}</div>;
}

const ICON: Record<Risk, string> = { low: "●", medium: "▲", high: "■" };
export function RiskBadge({ risk }: { risk: Risk }) {
  return <span className={`badge risk-${risk}`}><i aria-hidden="true">{ICON[risk]}</i>{risk} churn risk</span>;
}

export function Segmented<T extends string | number>({ label, options, value, onChange }:
  { label: string; options: { value: T; label: string }[]; value: T; onChange: (v: T) => void }) {
  return (
    <div className="segmented" role="group" aria-label={label}>
      {options.map((o) => (
        <button key={o.value} type="button" aria-pressed={o.value === value} onClick={() => onChange(o.value)}>{o.label}</button>
      ))}
    </div>
  );
}

export function Problem({ message, retry }: { message: string; retry?: () => void }) {
  return <div className="problem" role="alert"><p>{message}</p>{retry && <button type="button" onClick={retry}>Try again</button>}</div>;
}

export function Skeleton({ height }: { height: number }) {
  return <div className="skeleton" style={{ height }} role="status" aria-label="Loading" />;
}
