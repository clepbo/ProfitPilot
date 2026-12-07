import type { MappingEntry, MappingProblem, SchemaTable } from "@/lib/api";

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
