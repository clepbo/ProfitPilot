import type { EditorCell, EditorRow, RowChange } from "@/lib/api";

/** Changes typed in the editor and not saved yet, by row. */
export type Pending = Record<string, RowChange & { values: Record<string, string> }>;

export const rowKey = (row: { file_id: string; sheet: string; row: number }) =>
  `${row.file_id}|${row.sheet}|${row.row}`;

/** A cell as the person sees and types it. */
export function cellText(value: EditorCell | undefined): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "boolean") return value ? "TRUE" : "FALSE";
  return String(value);
}

function entry(pending: Pending, row: EditorRow) {
  return (
    pending[rowKey(row)] ?? {
      file_id: row.file_id,
      sheet: row.sheet,
      row: row.row,
      values: {},
    }
  );
}

function keep(pending: Pending, row: EditorRow, next: Pending[string]): Pending {
  const copy = { ...pending };
  const unchanged =
    Object.keys(next.values).length === 0 &&
    (next.removed === undefined || next.removed === row.removed);
  if (unchanged) delete copy[rowKey(row)];
  else copy[rowKey(row)] = next;
  return copy;
}

/** Type into one cell. Typing the value back as it was drops the change. */
export function setCell(pending: Pending, row: EditorRow, field: string, text: string): Pending {
  const current = entry(pending, row);
  const values = { ...current.values };
  if (text.trim() === cellText(row.values[field]).trim()) delete values[field];
  else values[field] = text;
  return keep(pending, row, { ...current, values });
}

/** Take a row out of the data, or bring it back. */
export function setRemoved(pending: Pending, row: EditorRow, removed: boolean): Pending {
  return keep(pending, row, { ...entry(pending, row), removed });
}

/** What a cell shows now: the typed change, else the saved value. */
export function shown(pending: Pending, row: EditorRow, field: string): string {
  const typed = pending[rowKey(row)]?.values[field];
  return typed !== undefined ? typed : cellText(row.values[field]);
}

export function isRemoved(pending: Pending, row: EditorRow): boolean {
  return pending[rowKey(row)]?.removed ?? row.removed;
}

export function toChanges(pending: Pending): RowChange[] {
  return Object.values(pending).map((p) => ({
    file_id: p.file_id,
    sheet: p.sheet,
    row: p.row,
    ...(Object.keys(p.values).length ? { values: p.values } : {}),
    ...(p.removed !== undefined ? { removed: p.removed } : {}),
  }));
}

export function plural(n: number, word: string, many = `${word}s`): string {
  return `${n.toLocaleString()} ${n === 1 ? word : many}`;
}
