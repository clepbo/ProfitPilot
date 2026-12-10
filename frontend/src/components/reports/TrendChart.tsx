"use client";

import { useId, useState } from "react";
import { formatValue, pointLabel, type Series } from "@/lib/reports";

const HEIGHT = 160;
const PAD_TOP = 12;
const PAD_BOTTOM = 24;

/**
 * One series over time as thin bars: one hue (brand), rounded data ends on
 * the baseline, a 2px gap between bars, a recessive baseline, labels only at
 * the ends. Hover or focus shows the exact value; the same numbers are in a
 * table under "See the numbers" for screen readers and print.
 */
export function TrendChart({ series, currency }: { series: Series; currency: string }) {
  const [active, setActive] = useState<number | null>(null);
  const id = useId();
  const points = series.points;
  const first = points[0];
  const lastPoint = points[points.length - 1];
  if (!first || !lastPoint) return null;
  const max = Math.max(...points.map((p) => p.y), 0);
  const width = Math.max(points.length * 14, 280);
  const slot = width / points.length;
  const bar = Math.max(Math.min(slot - 2, 28), 2);
  const plot = HEIGHT - PAD_TOP - PAD_BOTTOM;
  const scale = (y: number) => (max > 0 ? (y / max) * plot : 0);
  const shown = active === null ? null : (points[active] ?? null);
  const total = points.reduce((sum, p) => sum + p.y, 0);
  const best = points.reduce((a, p) => (p.y > a.y ? p : a), first);

  return (
    <figure className="m-0">
      <figcaption className="mb-2 flex flex-wrap items-baseline justify-between gap-2 text-sm">
        <span className="font-medium">{series.title}</span>
        <span className="text-xs text-fg-muted" aria-live="polite">
          {shown !== null
            ? `${pointLabel(shown.x, series.granularity)}: ${formatValue(
                shown.y,
                series.unit,
                currency,
              )}`
            : `Highest: ${pointLabel(best.x, series.granularity)}, ${formatValue(best.y, series.unit, currency, true)}`}
        </span>
      </figcaption>
      <div className="overflow-x-auto">
        <svg
          role="img"
          aria-labelledby={`${id}-desc`}
          viewBox={`0 0 ${width} ${HEIGHT}`}
          className="block h-40 w-full min-w-[280px]"
          preserveAspectRatio="none"
          onMouseLeave={() => setActive(null)}
        >
          <desc id={`${id}-desc`}>
            {`${series.title}, ${points.length} ${series.granularity}s, total ${formatValue(
              total,
              series.unit,
              currency,
            )}.`}
          </desc>
          <line
            x1={0}
            x2={width}
            y1={HEIGHT - PAD_BOTTOM}
            y2={HEIGHT - PAD_BOTTOM}
            className="stroke-line-strong"
            strokeWidth={1}
          />
          {points.map((p, i) => {
            const h = scale(p.y);
            const x = i * slot + (slot - bar) / 2;
            const y = HEIGHT - PAD_BOTTOM - h;
            const radius = Math.min(4, bar / 2, h);
            return (
              <g
                key={p.x}
                onMouseEnter={() => setActive(i)}
                onFocus={() => setActive(i)}
                onBlur={() => setActive(null)}
                tabIndex={-1}
              >
                {/* A hit target taller and wider than the bar. */}
                <rect x={i * slot} y={0} width={slot} height={HEIGHT} fill="transparent" />
                {h > 0 ? (
                  <path
                    d={`M${x},${HEIGHT - PAD_BOTTOM} V${y + radius} Q${x},${y} ${x + radius},${y} H${
                      x + bar - radius
                    } Q${x + bar},${y} ${x + bar},${y + radius} V${HEIGHT - PAD_BOTTOM} Z`}
                    className={
                      active === i
                        ? "fill-brand-700 dark:fill-brand-300"
                        : "fill-brand-500 dark:fill-brand-400"
                    }
                  />
                ) : null}
              </g>
            );
          })}
          <text x={0} y={HEIGHT - 6} className="fill-fg-muted text-[10px]">
            {pointLabel(first.x, series.granularity)}
          </text>
          <text x={width} y={HEIGHT - 6} textAnchor="end" className="fill-fg-muted text-[10px]">
            {pointLabel(lastPoint.x, series.granularity)}
          </text>
        </svg>
      </div>
      <details className="mt-2 text-sm">
        <summary className="cursor-pointer text-xs text-fg-muted hover:text-fg">
          See the numbers
        </summary>
        <div className="mt-2 max-h-56 overflow-auto rounded-lg border border-line">
          <table className="w-full text-left text-xs">
            <thead className="sticky top-0 bg-surface-muted text-fg-muted">
              <tr>
                <th className="px-3 py-1.5 font-medium">When</th>
                <th className="px-3 py-1.5 text-right font-medium">{series.title}</th>
              </tr>
            </thead>
            <tbody>
              {points.map((p) => (
                <tr key={p.x} className="border-t border-line">
                  <td className="px-3 py-1.5">{pointLabel(p.x, series.granularity)}</td>
                  <td className="px-3 py-1.5 text-right tabular-nums">
                    {formatValue(p.y, series.unit, currency)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}
