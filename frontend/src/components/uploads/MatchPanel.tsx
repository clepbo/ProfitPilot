"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import {
  validation,
  type CellValue,
  type MappingEntry,
  type MappingSheet,
  type MappingView,
} from "@/lib/api";
import { Notice, Spinner } from "../auth/ui";
import { Panel } from "../ui/PageHeader";
import { answerField, guessField, questions, withTable, type MatchQuestion } from "./mapping";

function shown(value: CellValue): string {
  if (value === null) return "";
  if (typeof value === "boolean") return value ? "TRUE" : "FALSE";
  return String(value);
}

function examples(sheet: MappingSheet | undefined, column: string): string {
  const values = sheet?.columns.find((c) => c.name === column)?.samples.map(shown) ?? [];
  return values.filter(Boolean).slice(0, 3).join(", ");
}

/**
 * After the files are read, matching happens on its own: when nothing
 * essential is missing we confirm the matches and start the data check
 * straight away. Otherwise we ask plain questions, one at a time, with
 * examples from the person's own file. The full column list stays one link
 * away for people who want it.
 */
export function MatchPanel({
  businessId,
  uploadId,
  onConfirmed,
}: {
  businessId: string;
  uploadId: string;
  onConfirmed: () => void;
}) {
  const [view, setView] = useState<MappingView | null>(null);
  const [entries, setEntries] = useState<MappingEntry[]>([]);
  const [asked, setAsked] = useState(0);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const started = useRef(false);
  const mappingLink = `/b/${businessId}/data/${uploadId}/mapping`;

  async function confirm(list: MappingEntry[]) {
    if (started.current) return;
    started.current = true;
    setSaving(true);
    setError("");
    const result = await validation.confirmMapping(businessId, uploadId, list);
    setSaving(false);
    if (result.ok) onConfirmed();
    else {
      started.current = false;
      setError(result.error);
    }
  }

  useEffect(() => {
    void validation.mapping(businessId, uploadId).then((result) => {
      if (!result.ok) return setError(result.error);
      setView(result.data);
      setEntries(result.data.entries);
      const open = questions(result.data.tables, result.data.entries);
      setAsked(open.filter((q) => q.kind === "field" || q.sheets.length > 0).length);
      if (result.data.can_edit && open.length === 0) void confirm(result.data.entries);
    });
    // Runs once per upload; confirm guards itself.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [businessId, uploadId]);

  function answer(next: MappingEntry[]) {
    setEntries(next);
    if (view && questions(view.tables, next).length === 0) void confirm(next);
  }

  if (error && !view) return <Notice tone="error">{error}</Notice>;
  const open = view ? questions(view.tables, entries) : [];
  if (!view || saving || (view.can_edit && open.length === 0 && !error))
    return (
      <Panel>
        <p className="flex items-center gap-3 text-sm">
          <Spinner />
          <span>
            <span className="block font-medium">Matching your sheets and checking your data…</span>
            <span className="block text-fg-muted">This usually takes a few seconds.</span>
          </span>
        </p>
      </Panel>
    );

  const answerable = open.filter((q) => q.kind === "field" || q.sheets.length > 0);
  const missing = open.flatMap((q) =>
    q.kind === "table" && q.sheets.length === 0 ? [q.table.label.toLowerCase()] : [],
  );
  const question = answerable[0];
  const number = Math.max(1, asked - answerable.length + 1);
  return (
    <Panel>
      <div className="flex flex-col gap-4 text-sm">
        {error ? <Notice tone="error">{error}</Notice> : null}
        {missing.length ? (
          <Notice tone="error">
            We also need your {missing.join(" and ")} to work out your profit. Add the file that has{" "}
            {missing.length === 1 ? "it" : "them"} with Add more files above.
          </Notice>
        ) : null}
        {question ? (
          <QuestionCard
            question={question}
            view={view}
            entries={entries}
            label={asked > 1 ? `Question ${number} of ${asked}` : "One quick question"}
            onAnswer={answer}
          />
        ) : null}
        <p className="text-fg-muted">
          Prefer to see everything?{" "}
          <Link href={mappingLink} className="link">
            Match the columns yourself
          </Link>
        </p>
      </div>
    </Panel>
  );
}

function QuestionCard({
  question,
  view,
  entries,
  label,
  onAnswer,
}: {
  question: MatchQuestion;
  view: MappingView;
  entries: MappingEntry[];
  label: string;
  onAnswer: (entries: MappingEntry[]) => void;
}) {
  const sheetOf = (e: MappingEntry | undefined) =>
    view.sheets.find((s) => s.file_id === e?.file_id && s.sheet === e?.sheet);

  if (question.kind === "table") {
    return (
      <fieldset className="flex flex-col gap-3">
        <legend className="mb-1">
          <span className="block text-xs font-medium uppercase tracking-wide text-fg-muted">
            {label}
          </span>
          <span className="block text-base font-semibold">
            Which sheet has your {question.table.label.toLowerCase()}?
          </span>
        </legend>
        <div className="grid gap-2 sm:grid-cols-2">
          {question.sheets.map((index) => {
            const entry = entries[index];
            const sheet = sheetOf(entry);
            if (!entry || !sheet) return null;
            return (
              <button
                key={`${entry.file_id}:${entry.sheet}`}
                type="button"
                className="rounded-lg border border-line px-4 py-3 text-left transition hover:border-brand-500 hover:bg-brand-50/50 dark:hover:bg-brand-900/20"
                onClick={() =>
                  onAnswer(
                    entries.map((e, i) =>
                      i === index ? withTable(e, question.table, guessField) : e,
                    ),
                  )
                }
              >
                <span className="block font-medium">{entry.sheet}</span>
                <span className="block truncate text-fg-muted">
                  {sheet.columns
                    .slice(0, 4)
                    .map((c) => c.name)
                    .join(", ")}
                </span>
              </button>
            );
          })}
        </div>
      </fieldset>
    );
  }

  const entry = entries[question.entry];
  const sheet = sheetOf(entry);
  if (!entry) return null;
  return (
    <fieldset className="flex flex-col gap-3">
      <legend className="mb-1">
        <span className="block text-xs font-medium uppercase tracking-wide text-fg-muted">
          {label}
        </span>
        <span className="block text-base font-semibold">
          In {entry.sheet}, which of these is the {question.field.label}?
        </span>
      </legend>
      <div className="grid gap-2 sm:grid-cols-2">
        {question.columns.map((column) => {
          const sample = examples(sheet, column);
          return (
            <button
              key={column}
              type="button"
              className="rounded-lg border border-line px-4 py-3 text-left transition hover:border-brand-500 hover:bg-brand-50/50 dark:hover:bg-brand-900/20"
              onClick={() =>
                onAnswer(
                  entries.map((e, i) =>
                    i === question.entry ? answerField(e, question.field.key, column) : e,
                  ),
                )
              }
            >
              <span className="block truncate font-medium">{sample || "(empty)"}</span>
              <span className="block truncate text-fg-muted">column “{column}”</span>
            </button>
          );
        })}
      </div>
    </fieldset>
  );
}
