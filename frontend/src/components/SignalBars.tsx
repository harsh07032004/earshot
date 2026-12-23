import { title } from "../format";
import type { SignalCount, SignalKind } from "../types";

const ORDER: SignalKind[] = ["pain_point", "objection", "churn", "buying", "competitor", "compliance"];
const NAME: Record<SignalKind, string> = {
  pain_point: "Pain points", objection: "Objections", churn: "Churn signals",
  buying: "Buying signals", competitor: "Competitors named", compliance: "Compliance flags",
};

/** Small multiples, one per kind, all on the same scale so lengths compare across groups. */
export function SignalBars({ signals }: { signals: SignalCount[] }) {
  const max = Math.max(1, ...signals.map((s) => s.mentions));
  return (
    <div className="signal-groups">
      {ORDER.map((kind) => {
        const rows = signals.filter((s) => s.kind === kind);
        return (
          <div key={kind}>
            <h3>{NAME[kind]}</h3>
            {rows.length === 0 ? <p className="muted">None in this period</p> : (
              <ul className="bars">
                {rows.map((s) => (
                  <li key={s.label}>
                    <span>{title(s.label)}</span>
                    <span className="track"><i style={{ width: `${(s.mentions / max) * 100}%` }} /><b>{s.mentions}</b></span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        );
      })}
    </div>
  );
}
