import { useId, useState, type KeyboardEvent, type PointerEvent } from "react";
import { day } from "../format";

export interface Point { day: string; value: number | null }
interface Props {
  points: Point[]; kind: "bar" | "line"; name: string;
  format: (v: number) => string; axis?: (v: number) => string; domain?: [number, number]; height?: number;
}

const W = 640, PAD = { top: 14, right: 12, bottom: 32, left: 40 };

function niceMax(v: number): number {
  const p = 10 ** Math.floor(Math.log10(Math.max(v, 1)));
  return [1, 2, 4, 5, 10].map((m) => m * p).find((m) => m >= v) ?? v;
}

/** One series over days. Hover, touch or arrow keys show a day's value; the table shows them all. */
export function TrendChart({ points, kind, name, format, axis = format, domain, height = 230 }: Props) {
  const [active, setActive] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const label = useId();
  const values = points.flatMap((p) => (p.value === null ? [] : [p.value]));
  const [lo, hi] = domain ?? [0, niceMax(Math.max(0, ...values))];
  const plotW = W - PAD.left - PAD.right, plotH = height - PAD.top - PAD.bottom, band = plotW / Math.max(points.length, 1);
  const x = (i: number) => PAD.left + band * (i + 0.5);
  const y = (v: number) => PAD.top + plotH * (1 - (v - lo) / (hi - lo || 1));
  const ticks = [lo, (lo + hi) / 2, hi];
  const step = Math.max(1, Math.ceil(points.length / 5));

  const segments: string[] = [];
  let pen = false;
  points.forEach((p, i) => {
    if (p.value === null) { pen = false; return; }
    segments.push(`${pen ? "L" : "M"}${x(i).toFixed(1)} ${y(p.value).toFixed(1)}`);
    pen = true;
  });

  const move = (e: PointerEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const i = Math.floor((((e.clientX - box.left) / box.width) * W - PAD.left) / band);
    setActive(i >= 0 && i < points.length ? i : null);
  };
  const keys = (e: KeyboardEvent) => {
    const d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!d) return;
    e.preventDefault();
    setActive((a) => Math.min(points.length - 1, Math.max(0, (a ?? (d > 0 ? -1 : points.length)) + d)));
  };
  const hit = active === null ? undefined : points[active];
  const show = (v: number | null) => (v === null ? "no data" : format(v));

  if (table) {
    return (
      <div className="chart">
        <div className="table-scroll" style={{ maxHeight: height }}>
          <table><thead><tr><th>Day</th><th className="num">{name}</th></tr></thead>
            <tbody>{points.map((p) => <tr key={p.day}><td>{day(p.day)}</td><td className="num">{show(p.value)}</td></tr>)}</tbody></table>
        </div>
        <button type="button" className="link" onClick={() => setTable(false)}>Show as chart</button>
      </div>
    );
  }
  return (
    <div className="chart">
      <div className="plot">
        <svg viewBox={`0 0 ${W} ${height}`} role="img" aria-labelledby={label} tabIndex={0}
          onPointerMove={move} onPointerDown={move} onPointerLeave={() => setActive(null)} onKeyDown={keys} onBlur={() => setActive(null)}>
          <title id={label}>{`${name} per day, ${points.length} days`}</title>
          {ticks.map((t) => (
            <g key={t}>
              <line className="grid" x1={PAD.left} x2={W - PAD.right} y1={y(t)} y2={y(t)} />
              <text className="tick" x={PAD.left - 8} y={y(t) + 5} textAnchor="end">{axis(t)}</text>
            </g>
          ))}
          {points.map((p, i) => (points.length - 1 - i) % step === 0 && (
            <text key={p.day} className="tick" x={x(i)} y={height - 8} textAnchor={i === points.length - 1 && points.length > 12 ? "end" : "middle"}>{day(p.day)}</text>
          ))}
          {active !== null && <line className="cursor" x1={x(active)} x2={x(active)} y1={PAD.top} y2={PAD.top + plotH} />}
          {kind === "bar" && points.map((p, i) => {
            if (!p.value) return null;
            const w = Math.min(24, Math.max(1.5, band - 2)), h = y(lo) - y(p.value), r = Math.min(4, w / 2, h);
            const left = x(i) - w / 2, top = y(p.value);
            return <path key={p.day} className={active === i ? "bar on" : "bar"}
              d={`M${left} ${top + h}V${top + r}Q${left} ${top} ${left + r} ${top}H${left + w - r}Q${left + w} ${top} ${left + w} ${top + r}V${top + h}Z`} />;
          })}
          {kind === "line" && <path className="line" d={segments.join("")} />}
          {kind === "line" && active !== null && hit?.value != null && <circle className="dot" cx={x(active)} cy={y(hit.value)} r={5} />}
        </svg>
        {active !== null && hit && (
          <div className="tooltip" style={{ left: `${(x(active) / W) * 100}%`, transform: `translateX(${active > points.length / 2 ? "calc(-100% - 10px)" : "10px"})` }}>
            <span>{day(hit.day)}</span><strong>{show(hit.value)}</strong>
          </div>
        )}
      </div>
      <div className="sr" aria-live="polite">{hit ? `${day(hit.day)}: ${show(hit.value)}` : ""}</div>
      <button type="button" className="link" onClick={() => setTable(true)}>Show as table</button>
    </div>
  );
}
