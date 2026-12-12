"use client";

import { useEffect, useId, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { niceTicks, slices as toSlices, sortRows, type Slice } from "@/lib/dashboards";
import { formatValue, percent, type ColumnUnit, type DetailTable, type Unit } from "@/lib/reports";

/*
 * Dashboard charts, drawn in SVG with no chart library. Following the
 * project's chart rules: one hue for a single series (brand), categorical
 * colours in fixed order and by entity for splits, 2px lines, 4px rounded
 * bar ends on the baseline, 2px gaps, a recessive grid, one y-axis, and a
 * hover/focus readout on every mark. Every chart can be read as a table.
 */

function useWidth<T extends HTMLElement>(): [React.RefObject<T | null>, number] {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    const measure = () => setWidth(node.getBoundingClientRect().width);
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  return [ref, width];
}

export function seriesColour(slot: number | null): string {
  return slot === null ? "var(--series-other)" : `var(--series-${slot + 1})`;
}

export type Point = { key: string; label: string; value: number };

const HEIGHT = 220;
const PAD = { top: 12, right: 8, bottom: 26, left: 48 };

/**
 * Values along an axis: an area line for a trend over time, or columns for
 * a few categories. `onPick` makes each point clickable (e.g. zoom into a
 * month); the hint under the chart says so.
 */
export function XYChart({
  points,
  unit,
  currency,
  mode,
  label,
  onPick,
  pickHint,
}: {
  points: Point[];
  unit: Unit;
  currency: string;
  mode: "area" | "columns";
  label: string;
  onPick?: (point: Point) => void;
  pickHint?: string;
}) {
  const [box, width] = useWidth<HTMLDivElement>();
  const [active, setActive] = useState<number | null>(null);
  const id = useId();
  const n = points.length;
  const max = Math.max(...points.map((p) => p.value), 0);
  const ticks = niceTicks(max);
  const top = ticks[ticks.length - 1] || 1;
  const plotW = Math.max(width - PAD.left - PAD.right, 10);
  const plotH = HEIGHT - PAD.top - PAD.bottom;
  const slot = n ? plotW / n : plotW;
  const xOf = (i: number) =>
    PAD.left + (mode === "columns" || n === 1 ? slot * i + slot / 2 : (plotW * i) / (n - 1));
  const yOf = (v: number) => PAD.top + plotH - (Math.max(v, 0) / top) * plotH;
  const short = (v: number) => formatValue(v, unit, currency, true);

  const pick = (event: PointerEvent<SVGSVGElement>) => {
    const rect = event.currentTarget.getBoundingClientRect();
    const x = event.clientX - rect.left - PAD.left;
    const i =
      mode === "columns" || n === 1 ? Math.floor(x / slot) : Math.round((x / plotW) * (n - 1));
    setActive(Math.min(Math.max(i, 0), n - 1));
  };
  const onKey = (event: KeyboardEvent<SVGSVGElement>) => {
    if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
      event.preventDefault();
      const step = event.key === "ArrowRight" ? 1 : -1;
      setActive((a) => Math.min(Math.max((a ?? (step > 0 ? -1 : n)) + step, 0), n - 1));
    } else if ((event.key === "Enter" || event.key === " ") && onPick && active !== null) {
      event.preventDefault();
      const p = points[active];
      if (p) onPick(p);
    }
  };

  const shown = active === null ? null : points[active];
  const everyNth =
    mode === "columns" && slot >= 34
      ? 1
      : Math.max(1, Math.ceil(n / Math.max(Math.floor(plotW / 70), 2)));
  const fit = (text: string) => {
    const room = Math.floor((mode === "columns" && everyNth === 1 ? slot : 70) / 7);
    return text.length > room ? text.slice(0, Math.max(room, 3)) : text;
  };
  const bar = Math.max(Math.min(slot - 2, 36), 2);
  const line = points.map((p, i) => `${i ? "L" : "M"}${xOf(i)},${yOf(p.value)}`).join(" ");
  const base = PAD.top + plotH;

  return (
    <div ref={box} className="relative">
      {width > 0 && n > 0 ? (
        <svg
          role="img"
          aria-labelledby={`${id}-desc`}
          width={width}
          height={HEIGHT}
          tabIndex={0}
          className={`block rounded-md outline-none focus-visible:ring-4 focus-visible:ring-(--ring) ${
            onPick ? "cursor-pointer" : ""
          }`}
          onPointerMove={pick}
          onPointerLeave={() => setActive(null)}
          onBlur={() => setActive(null)}
          onKeyDown={onKey}
          onClick={() => {
            if (onPick && shown) onPick(shown);
          }}
        >
          <desc id={`${id}-desc`}>
            {`${label}: ${n} values, highest ${short(max)}. Use the arrow keys to read each value.`}
          </desc>
          {ticks.map((t) => (
            <g key={t}>
              <line
                x1={PAD.left}
                x2={PAD.left + plotW}
                y1={yOf(t)}
                y2={yOf(t)}
                className={t === 0 ? "stroke-line-strong" : "stroke-line"}
                strokeDasharray={t === 0 ? undefined : "2 4"}
              />
              <text
                x={PAD.left - 8}
                y={yOf(t)}
                dy="0.32em"
                textAnchor="end"
                className="fill-fg-muted text-[11px] tabular-nums"
              >
                {short(t)}
              </text>
            </g>
          ))}
          {points.map((p, i) =>
            i % everyNth === 0 ? (
              <text
                key={p.key}
                x={Math.min(Math.max(xOf(i), PAD.left + 14), PAD.left + plotW - 14)}
                y={HEIGHT - 8}
                textAnchor="middle"
                className="fill-fg-muted text-[11px]"
              >
                {fit(p.label)}
              </text>
            ) : null,
          )}
          {mode === "area" ? (
            <>
              <path
                d={`${line} L${xOf(n - 1)},${base} L${xOf(0)},${base} Z`}
                fill="var(--chart-fill)"
              />
              <path
                d={line}
                fill="none"
                stroke="var(--chart-line)"
                strokeWidth={2}
                strokeLinejoin="round"
              />
            </>
          ) : (
            points.map((p, i) => {
              const h = base - yOf(p.value);
              const x = xOf(i) - bar / 2;
              const y = base - h;
              const r = Math.min(4, bar / 2, h);
              return h > 0 ? (
                <path
                  key={p.key}
                  d={`M${x},${base} V${y + r} Q${x},${y} ${x + r},${y} H${x + bar - r} Q${x + bar},${y} ${
                    x + bar
                  },${y + r} V${base} Z`}
                  fill="var(--chart-line)"
                  opacity={active === null || active === i ? 1 : 0.45}
                />
              ) : null;
            })
          )}
          {shown && active !== null ? (
            <g pointerEvents="none">
              {mode === "area" ? (
                <>
                  <line
                    x1={xOf(active)}
                    x2={xOf(active)}
                    y1={PAD.top}
                    y2={base}
                    className="stroke-fg-muted"
                    strokeWidth={1}
                  />
                  <circle
                    cx={xOf(active)}
                    cy={yOf(shown.value)}
                    r={4.5}
                    fill="var(--chart-line)"
                    stroke="var(--surface)"
                    strokeWidth={2}
                  />
                </>
              ) : null}
            </g>
          ) : null}
        </svg>
      ) : (
        <div style={{ height: HEIGHT }} />
      )}
      {shown && active !== null ? (
        <div
          role="status"
          className="pointer-events-none absolute top-1 z-10 rounded-lg border border-line bg-surface px-3 py-2 text-xs shadow-lg"
          style={{
            left: Math.min(Math.max(xOf(active) - 70, 0), Math.max(width - 140, 0)),
          }}
        >
          <p className="text-sm font-semibold tabular-nums">
            {formatValue(shown.value, unit, currency)}
          </p>
          <p className="text-fg-muted">{shown.label}</p>
          {onPick && pickHint ? <p className="mt-1 text-fg-muted">{pickHint}</p> : null}
        </div>
      ) : null}
    </div>
  );
}

/**
 * Ranked horizontal bars, biggest first, with the value at the end of each
 * bar. With `onPick`, each row is a button (e.g. show only this outlet).
 */
export function RankBars({
  rows,
  value,
  unit,
  currency,
  onPick,
  pickLabel,
  selected,
  limit = 8,
}: {
  rows: DetailTable["rows"];
  value: string;
  unit: ColumnUnit;
  currency: string;
  onPick?: (row: DetailTable["rows"][number]) => void;
  pickLabel?: (label: string) => string;
  selected?: string;
  limit?: number;
}) {
  const [all, setAll] = useState(false);
  const shown = all ? rows : rows.slice(0, limit);
  const max = Math.max(...rows.map((r) => Math.abs(Number(r[value] ?? 0))), 0) || 1;
  return (
    <div>
      <ol className="flex flex-col gap-1">
        {shown.map((row, i) => {
          const label = String(row.label ?? "—");
          const amount = Number(row[value] ?? 0);
          const dim = selected !== undefined && selected !== label;
          const inner = (
            <>
              <span className="w-6 shrink-0 text-right text-xs text-fg-muted tabular-nums">
                {i + 1}
              </span>
              <span className="min-w-0 flex-1">
                <span className="flex items-baseline justify-between gap-3 text-sm">
                  <span className="truncate">{label}</span>
                  <span className="shrink-0 font-medium tabular-nums">
                    {formatValue(amount, unit, currency, true)}
                  </span>
                </span>
                <span className="mt-1 block h-2 rounded-full bg-surface-muted">
                  <span
                    className="block h-2 rounded-full"
                    style={{
                      width: `${Math.max((Math.abs(amount) / max) * 100, 1)}%`,
                      background: "var(--chart-line)",
                      opacity: dim ? 0.4 : 1,
                    }}
                  />
                </span>
              </span>
            </>
          );
          return (
            <li key={`${label}-${i}`}>
              {onPick ? (
                <button
                  type="button"
                  onClick={() => onPick(row)}
                  aria-label={pickLabel ? pickLabel(label) : label}
                  className="flex w-full items-center gap-3 rounded-md px-1.5 py-1.5 text-left transition hover:bg-surface-muted focus-visible:ring-4 focus-visible:ring-(--ring) focus-visible:outline-none"
                >
                  {inner}
                </button>
              ) : (
                <div className="flex items-center gap-3 px-1.5 py-1.5">{inner}</div>
              )}
            </li>
          );
        })}
      </ol>
      {rows.length > limit ? (
        <button type="button" className="link mt-2 text-sm" onClick={() => setAll(!all)}>
          {all ? "Show fewer" : `Show all ${rows.length}`}
        </button>
      ) : null}
    </div>
  );
}

const DONUT = 168;
const RING = 26;

/** Shares of a whole: at most five slices, the rest folded into "Other". */
export function Donut({
  rows,
  value,
  unit,
  currency,
  label,
  onPick,
  selected,
}: {
  rows: DetailTable["rows"];
  value: string;
  unit: ColumnUnit;
  currency: string;
  label: string;
  onPick?: (slice: Slice) => void;
  selected?: string;
}) {
  const { slices, total } = toSlices(rows, value);
  return <SliceDonut {...{ slices, total, unit, currency, label, onPick, selected }} />;
}

export function SliceDonut({
  slices,
  total,
  unit,
  currency,
  label,
  onPick,
  selected,
}: {
  slices: Slice[];
  total: number;
  unit: ColumnUnit;
  currency: string;
  label: string;
  onPick?: (slice: Slice) => void;
  selected?: string;
}) {
  const [active, setActive] = useState<number | null>(null);
  const r = DONUT / 2 - RING / 2;
  const c = 2 * Math.PI * r;
  const lengths = slices.map((s) => (total ? (s.value / total) * c : 0));
  const offsets = lengths.map((_, i) => lengths.slice(0, i).reduce((a, b) => a + b, 0));
  const shown = active === null ? null : slices[active];
  return (
    <div className="@container">
      <div className="flex flex-col items-center gap-4 @md:flex-row">
        <svg
          width={DONUT}
          height={DONUT}
          viewBox={`0 0 ${DONUT} ${DONUT}`}
          role="img"
          aria-label={`${label}: ${slices
            .map((s) => `${s.label} ${percent(total ? s.value / total : 0)}`)
            .join(", ")}`}
          className="shrink-0"
        >
          <g transform={`rotate(-90 ${DONUT / 2} ${DONUT / 2})`}>
            {slices.map((s, i) => {
              const length = lengths[i] ?? 0;
              const gap = slices.length > 1 ? Math.min(2, length / 2) : 0;
              const dash = `${Math.max(length - gap, 0)} ${c}`;
              return (
                <circle
                  key={s.label}
                  cx={DONUT / 2}
                  cy={DONUT / 2}
                  r={r}
                  fill="none"
                  stroke={seriesColour(s.colour)}
                  strokeWidth={active === i ? RING + 4 : RING}
                  strokeDasharray={dash}
                  strokeDashoffset={-(offsets[i] ?? 0)}
                  opacity={selected && selected !== s.label ? 0.35 : 1}
                  onPointerEnter={() => setActive(i)}
                  onPointerLeave={() => setActive(null)}
                  onClick={() => onPick?.(s)}
                  className={onPick ? "cursor-pointer" : undefined}
                />
              );
            })}
          </g>
          <text
            x="50%"
            y="47%"
            textAnchor="middle"
            className="fill-fg text-[15px] font-semibold tabular-nums"
          >
            {formatValue(shown ? shown.value : total, unit, currency, true)}
          </text>
          <text x="50%" y="59%" textAnchor="middle" className="fill-fg-muted text-[11px]">
            {shown ? percent(total ? shown.value / total : 0) : "Total"}
          </text>
        </svg>
        <ul className="flex w-full min-w-0 flex-col gap-1 text-sm">
          {slices.map((s, i) => {
            const content = (
              <>
                <span
                  aria-hidden="true"
                  className="h-3 w-3 shrink-0 rounded-sm"
                  style={{ background: seriesColour(s.colour) }}
                />
                <span className="min-w-0 flex-1 truncate">{s.label}</span>
                <span className="shrink-0 text-fg-muted tabular-nums">
                  {percent(total ? s.value / total : 0)}
                </span>
                <span className="w-16 shrink-0 text-right font-medium tabular-nums">
                  {formatValue(s.value, unit, currency, true)}
                </span>
              </>
            );
            const pickable = onPick && s.colour !== null;
            return (
              <li
                key={s.label}
                onPointerEnter={() => setActive(i)}
                onPointerLeave={() => setActive(null)}
              >
                {pickable ? (
                  <button
                    type="button"
                    onClick={() => onPick(s)}
                    aria-pressed={selected === s.label}
                    className={`flex w-full items-center gap-2 rounded-md px-1.5 py-1 text-left transition hover:bg-surface-muted focus-visible:ring-4 focus-visible:ring-(--ring) focus-visible:outline-none ${
                      selected === s.label ? "bg-surface-muted font-medium" : ""
                    }`}
                  >
                    {content}
                  </button>
                ) : (
                  <div className="flex items-center gap-2 px-1.5 py-1">{content}</div>
                )}
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}

/** A ranking table: click a heading to sort by it. */
export function RankTable({
  table,
  currency,
  rows,
  sortBy,
  onPick,
  pickColumn,
}: {
  table: DetailTable;
  currency: string;
  rows: DetailTable["rows"];
  sortBy?: string;
  onPick?: (row: DetailTable["rows"][number]) => void;
  pickColumn?: string;
}) {
  const firstNumber = table.columns.find((c) => c.unit !== "text" && c.unit !== "date")?.key;
  const [sort, setSort] = useState<{ column: string; descending: boolean } | null>(
    sortBy || firstNumber ? { column: sortBy || firstNumber || "", descending: true } : null,
  );
  const [all, setAll] = useState(false);
  const sorted = sort ? sortRows(rows, sort.column, sort.descending) : rows;
  const shown = all ? sorted : sorted.slice(0, 10);
  return (
    <div>
      <div className="overflow-x-auto rounded-lg border border-line">
        <table className="w-full text-left text-sm">
          <thead className="bg-surface-muted text-xs text-fg-muted">
            <tr>
              <th scope="col" className="w-10 px-3 py-2 text-right font-medium">
                #
              </th>
              {table.columns.map((col) => {
                const numeric = col.unit !== "text" && col.unit !== "date";
                const active = sort?.column === col.key;
                return (
                  <th
                    key={col.key}
                    scope="col"
                    aria-sort={active ? (sort?.descending ? "descending" : "ascending") : "none"}
                    className={`px-3 py-2 font-medium whitespace-nowrap ${numeric ? "text-right" : ""}`}
                  >
                    <button
                      type="button"
                      className={`inline-flex items-center gap-1 hover:text-fg ${active ? "text-fg" : ""}`}
                      onClick={() =>
                        setSort({
                          column: col.key,
                          descending: active ? !sort?.descending : numeric,
                        })
                      }
                    >
                      {col.label}
                      <span aria-hidden="true" className="text-[10px]">
                        {active ? (sort?.descending ? "▼" : "▲") : ""}
                      </span>
                    </button>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {shown.map((row, i) => (
              <tr key={i} className="border-t border-line hover:bg-surface-muted/60">
                <td className="px-3 py-2 text-right text-xs text-fg-muted tabular-nums">{i + 1}</td>
                {table.columns.map((col, c) => {
                  const text = formatValue(row[col.key], col.unit, currency);
                  const pickable = c === 0 && onPick && pickColumn && row[pickColumn];
                  return (
                    <td
                      key={col.key}
                      className={`px-3 py-2 whitespace-nowrap ${
                        col.unit === "text" || col.unit === "date" ? "" : "text-right tabular-nums"
                      } ${col.unit === "change" ? changeColour(row[col.key]) : ""}`}
                    >
                      {pickable ? (
                        <button
                          type="button"
                          className="link text-left"
                          onClick={() => onPick(row)}
                          title={`Show only ${text}`}
                        >
                          {text}
                        </button>
                      ) : (
                        text
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length > 10 ? (
        <button type="button" className="link mt-2 text-sm" onClick={() => setAll(!all)}>
          {all ? "Show fewer" : `Show all ${rows.length}`}
        </button>
      ) : null}
    </div>
  );
}

function changeColour(value: unknown): string {
  if (typeof value !== "number" || Math.abs(value) < 0.005) return "text-fg-muted";
  return value > 0 ? "text-brand-700 dark:text-brand-300" : "text-red-700 dark:text-red-300";
}

/** The plain table behind any chart, for reading exact values. */
export function ValuesTable({
  rows,
  unit,
  currency,
  heading,
}: {
  rows: { label: string; value: number }[];
  unit: ColumnUnit;
  currency: string;
  heading: string;
}) {
  return (
    <div className="max-h-64 overflow-auto rounded-lg border border-line">
      <table className="w-full text-left text-sm">
        <thead className="sticky top-0 bg-surface-muted text-xs text-fg-muted">
          <tr>
            <th className="px-3 py-1.5 font-medium">{heading}</th>
            <th className="px-3 py-1.5 text-right font-medium">Value</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={`${r.label}-${i}`} className="border-t border-line">
              <td className="px-3 py-1.5">{r.label}</td>
              <td className="px-3 py-1.5 text-right tabular-nums">
                {formatValue(r.value, unit, currency)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
