import { Fragment } from "react";
import { title } from "../format";
import type { Signal } from "../types";

interface Part { text: string; signals: Signal[] }

/** Splits one line at every quote boundary, so overlapping quotes each stay marked. */
export function mark(text: string, signals: Signal[]): Part[] {
  const spans = signals.flatMap((s) => {
    const at = text.toLowerCase().indexOf(s.quote.toLowerCase());
    return at < 0 ? [] : [{ from: at, to: at + s.quote.length, s }];
  });
  const cuts = [...new Set([0, text.length, ...spans.flatMap((s) => [s.from, s.to])])].sort((a, b) => a - b);
  return cuts.slice(0, -1).map((from, i) => ({
    text: text.slice(from, cuts[i + 1]), signals: spans.filter((s) => s.from <= from && s.to > from).map((s) => s.s),
  }));
}

export function Transcript({ text, signals }: { text: string; signals: Signal[] }) {
  return (
    <ol className="transcript">
      {text.split("\n").filter(Boolean).map((line, i) => {
        const cut = line.indexOf(":");
        const who = cut > 0 ? line.slice(0, cut) : "";
        return (
          <li key={i} className={who.toLowerCase() === "agent" ? "agent" : "customer"}>
            {who && <span className="who">{who}</span>}
            <p>{mark(line.slice(cut + 1).trim(), signals).map((p, j) => (
              <Fragment key={j}>{p.signals.length === 0 ? p.text : (
                <mark>{p.text}<small>{p.signals.map((s) => title(s.kind === "competitor" ? `competitor: ${s.label}` : s.label)).join(", ")}</small></mark>
              )}</Fragment>
            ))}</p>
          </li>
        );
      })}
    </ol>
  );
}
