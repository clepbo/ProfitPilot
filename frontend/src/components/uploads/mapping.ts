import type {
  MappingEntry,
  MappingProblem,
  MappingSheet,
  SchemaField,
  SchemaTable,
} from "@/lib/api";

/**
 * What stops a mapping from being confirmed. Mirrors
 * backend/core/validation/mapping.py `problems`, which checks again on save.
 */
export function mappingProblems(tables: SchemaTable[], entries: MappingEntry[]): MappingProblem[] {
  const found: MappingProblem[] = [];
  const used = new Set(entries.map((e) => e.table).filter(Boolean));
  for (const table of tables) {
    if (table.required && !used.has(table.key))
      found.push({
        file_id: null,
        sheet: null,
        table: table.key,
        field: null,
        message: `Choose the sheet that holds ${table.label}. It's required.`,
      });
  }
  for (const entry of entries) {
    const table = tables.find((t) => t.key === entry.table);
    if (!table) continue;
    const mapped = new Map<string, string[]>();
    for (const [column, field] of Object.entries(entry.columns)) {
      if (field) mapped.set(field, [...(mapped.get(field) ?? []), column]);
    }
    for (const field of table.fields) {
      const columns = mapped.get(field.key) ?? [];
      const base = {
        file_id: entry.file_id,
        sheet: entry.sheet,
        table: table.key,
        field: field.key,
      };
      if (field.required && columns.length === 0)
        found.push({
          ...base,
          message: `${entry.sheet}: choose the column that holds ${field.label}. It's required.`,
        });
      else if (columns.length > 1)
        found.push({
          ...base,
          message: `${entry.sheet}: ${field.label} is chosen for more than one column (${columns.join(", ")}). Pick one.`,
        });
    }
  }
  return found;
}

/** Change which table a sheet holds; columns are kept only where the field exists. */
export function withTable(
  entry: MappingEntry,
  table: SchemaTable | undefined,
  guess: (column: string, table: SchemaTable) => string | null,
): MappingEntry {
  const columns: Record<string, string | null> = {};
  const used = new Set<string>();
  for (const column of Object.keys(entry.columns)) {
    const field = table ? guess(column, table) : null;
    columns[column] = field && !used.has(field) ? field : null;
    if (field) used.add(field);
  }
  return { ...entry, table: table?.key ?? null, columns };
}

function normalize(name: string): string {
  const spaced = name.replace(/(?<=[a-z0-9])(?=[A-Z])/g, " ");
  const key = spaced.toLowerCase().replace(/[^a-z0-9]/g, "");
  return key.length > 3 && key.endsWith("s") && !key.endsWith("ss") ? key.slice(0, -1) : key;
}

/** The field whose name or a usual synonym matches a column, for a newly chosen table. */
export function guessField(column: string, table: SchemaTable): string | null {
  const wanted = normalize(column);
  const field = table.fields.find((f) =>
    [f.key, f.label, ...f.synonyms].some((name) => normalize(name) === wanted),
  );
  return field?.key ?? null;
}

export const SEVERITY_LABEL = { error: "Needs correction", warning: "Warning" } as const;

/** The next thing we must ask, in the order a person would answer it. */
export type MatchQuestion =
  | { kind: "table"; table: SchemaTable; sheets: number[] }
  | { kind: "field"; entry: number; table: SchemaTable; field: SchemaField; columns: string[] };

export function questions(tables: SchemaTable[], entries: MappingEntry[]): MatchQuestion[] {
  const found: MatchQuestion[] = [];
  for (const problem of mappingProblems(tables, entries)) {
    const table = tables.find((t) => t.key === problem.table);
    if (!table) continue;
    if (!problem.sheet) {
      // A required table nobody holds: offer the sheets not used yet. With
      // none, the file is missing and only adding it helps.
      const free = entries.map((e, i) => (e.table ? -1 : i)).filter((i) => i >= 0);
      found.push({ kind: "table", table, sheets: free });
      continue;
    }
    const index = entries.findIndex(
      (e) => e.sheet === problem.sheet && e.file_id === problem.file_id,
    );
    const entry = entries[index];
    const field = table.fields.find((f) => f.key === problem.field);
    if (!entry || !field) continue;
    const picked = Object.entries(entry.columns)
      .filter(([, value]) => value === field.key)
      .map(([name]) => name);
    found.push({
      kind: "field",
      entry: index,
      table,
      field,
      columns: picked.length > 1 ? picked : Object.keys(entry.columns),
    });
  }
  // Questions about the sheets we have come before missing files.
  return [...found.filter((q) => q.kind === "field"), ...found.filter((q) => q.kind === "table")];
}

/** Answer a field question: this column holds the field, and no other does. */
export function answerField(entry: MappingEntry, field: string, column: string): MappingEntry {
  const columns = { ...entry.columns };
  for (const [name, value] of Object.entries(columns)) if (value === field) columns[name] = null;
  columns[column] = field;
  return { ...entry, columns };
}

/**
 * What we can already tell from the columns before the data check runs:
 * empty columns, gaps in required fields, values that don't look like the
 * numbers or dates a field needs. Hints only; the check decides.
 */
export function columnFlags(
  sheet: MappingSheet,
  entry: MappingEntry,
  table: SchemaTable,
): string[] {
  const flags: string[] = [];
  for (const column of sheet.columns) {
    const field = table.fields.find((f) => f.key === entry.columns[column.name]);
    if (!field) continue;
    const blank = column.blank ?? 0;
    if (column.type === "empty") {
      flags.push(`${field.label} (column “${column.name}”) is empty.`);
      continue;
    }
    if (field.required && blank > 0)
      flags.push(
        `${field.label}: ${blank.toLocaleString()} ${blank === 1 ? "row has" : "rows have"} no value, so ${blank === 1 ? "it" : "they"} can't be used.`,
      );
    if (field.type === "number" && ["text", "date", "mixed"].includes(column.type))
      flags.push(
        `${field.label}: ${column.type === "mixed" ? "some values" : "the values"} in “${column.name}” don't look like numbers.`,
      );
    if (
      (field.type === "date" || field.type === "datetime") &&
      ["text", "mixed"].includes(column.type)
    )
      flags.push(`${field.label}: some values in “${column.name}” may not be dates.`);
  }
  return flags;
}
