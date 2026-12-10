"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import {
  workspaces,
  type AnswerValue,
  type Business,
  type IndustryChoice,
  type ProfileQuestion,
} from "@/lib/api";
import { Notice, Spinner } from "../auth/ui";
import {
  ArrowLeftIcon,
  ArrowRightIcon,
  BedIcon,
  CheckIcon,
  DotsIcon,
  FactoryIcon,
  FoodIcon,
  ShopIcon,
  ToolsIcon,
  TruckIcon,
} from "../ui/icons";
import { Logo } from "../ui/Logo";
import {
  answerText,
  capitalise,
  isAnswered,
  needsNote,
  NOTE,
  NOTE_MAX,
  setupQuestions,
  summaryLabel,
  toggle,
  type Answers,
} from "./profile";

const ICONS: Record<string, (p: React.SVGProps<SVGSVGElement>) => React.ReactElement> = {
  food: FoodIcon,
  shop: ShopIcon,
  truck: TruckIcon,
  tools: ToolsIcon,
  bed: BedIcon,
  factory: FactoryIcon,
  other: DotsIcon,
};

type Loaded = {
  business: Business;
  industries: IndustryChoice[];
  industry: string;
  answers: Answers;
};

/**
 * Setting up a business: what kind of business it is, then a few taps
 * about how it runs. Each answer is saved as it's given, so leaving
 * halfway loses nothing. The answers decide how uploads are read.
 */
export function Onboarding() {
  const { businessId } = useParams<{ businessId: string }>();
  const router = useRouter();
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [loadError, setLoadError] = useState("");

  useEffect(() => {
    let cancelled = false;
    void Promise.all([
      workspaces.get(businessId),
      workspaces.onboarding(),
      workspaces.profile(businessId),
    ]).then(([biz, catalogue, profile]) => {
      if (cancelled) return;
      if (biz.status === 401) {
        router.replace(`/login?next=${encodeURIComponent(`/welcome/${businessId}`)}`);
        return;
      }
      if (!biz.ok) return setLoadError(biz.error);
      if (!biz.data.permissions.includes("manage_business")) {
        router.replace(`/b/${businessId}`);
        return;
      }
      if (!catalogue.ok) return setLoadError(catalogue.error);
      if (!profile.ok) return setLoadError(profile.error);
      setLoaded({
        business: biz.data,
        industries: catalogue.data.industries,
        industry: profile.data.industry,
        // Only answers the owner gave are pre-filled; defaults stay unpicked
        // on a first run so nothing looks chosen for them.
        answers: biz.data.onboarded ? profile.data.answers : pickNote(profile.data.answers),
      });
    });
    return () => {
      cancelled = true;
    };
  }, [businessId, router]);

  return (
    <div className="flex min-h-screen flex-col">
      {loaded ? (
        <Flow key={businessId} {...loaded} />
      ) : (
        <>
          <TopBar />
          <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col justify-center gap-4 px-4">
            {loadError ? (
              <>
                <Notice tone="error">{loadError}</Notice>
                <Link href="/app?choose=1" className="link text-sm">
                  Go to your businesses
                </Link>
              </>
            ) : (
              <p className="flex items-center gap-3 text-sm text-fg-muted">
                <Spinner className="h-5 w-5 text-brand-600" /> Loading…
              </p>
            )}
          </main>
        </>
      )}
    </div>
  );
}

function pickNote(answers: Answers): Answers {
  return answers[NOTE] ? { [NOTE]: answers[NOTE] } : {};
}

function TopBar({ action }: { action?: React.ReactNode }) {
  return (
    <header className="border-b border-line bg-surface">
      <div className="mx-auto flex h-16 max-w-5xl items-center justify-between px-4 sm:px-6">
        <Logo />
        {action}
      </div>
    </header>
  );
}

function Flow({ business, industries, industry: initialIndustry, answers: initial }: Loaded) {
  const router = useRouter();
  const [industryKey, setIndustryKey] = useState(initialIndustry);
  const [answers, setAnswers] = useState<Answers>(initial);
  const [step, setStep] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const headingRef = useRef<HTMLHeadingElement>(null);
  const firstRender = useRef(true);

  const industry = industries.find((i) => i.key === industryKey);
  const questions = useMemo(() => setupQuestions(industry), [industry]);
  // Before an industry is picked, count the questions every business gets.
  const total = 1 + (industry ? questions.length : setupQuestions(industries[0]).length);
  const question = step > 0 ? questions[step - 1] : undefined;
  const home = `/b/${business.id}`;

  // Move focus to the new question so screen readers announce it.
  useEffect(() => {
    if (firstRender.current) {
      firstRender.current = false;
      return;
    }
    headingRef.current?.focus();
  }, [step]);

  async function save(next: Answers, complete: boolean): Promise<boolean> {
    if (!industryKey) return false;
    setBusy(true);
    setError("");
    const result = await workspaces.saveProfile(business.id, {
      industry: industryKey,
      answers: next,
      complete,
    });
    setBusy(false);
    if (!result.ok) {
      setError(result.error);
      return false;
    }
    return true;
  }

  async function advance(override?: { key: string; value: AnswerValue }) {
    const current = override ? { ...answers, [override.key]: override.value } : answers;
    if (override) setAnswers(current);
    const last = step >= total - 1;
    // Send what this step asked; the server keeps earlier answers.
    const sent: Answers =
      step === 0
        ? needsNote(industry)
          ? { [NOTE]: String(current[NOTE] ?? "") }
          : {}
        : { [question!.key]: current[question!.key] ?? defaultFor(question!) };
    if (!(await save(sent, last))) return;
    if (last) router.push(home);
    else setStep(step + 1);
  }

  async function skip() {
    // Nothing to save until they've said what kind of business it is.
    if (industryKey && (await save({}, true))) router.push(home);
    else if (!industryKey) router.push(home);
  }

  const canContinue =
    step === 0
      ? Boolean(industry) && (!needsNote(industry) || String(answers[NOTE] ?? "").trim() !== "")
      : question!.type === "multi" || isAnswered(question!, answers[question!.key]);

  return (
    <>
      <TopBar
        action={
          <button type="button" onClick={() => void skip()} className="btn btn-ghost px-3">
            Skip for now
          </button>
        }
      />
      <Progress step={step} total={total} />
      <main className="mx-auto grid w-full max-w-5xl flex-1 gap-10 px-4 pt-8 pb-16 sm:px-6 sm:pt-12 lg:grid-cols-[minmax(0,1fr)_18rem]">
        <form
          className="flex max-w-2xl flex-col"
          onSubmit={(event) => {
            event.preventDefault();
            if (canContinue && !busy) void advance();
          }}
        >
          <p className="text-sm font-medium text-fg-muted">
            {step === 0 ? `Setting up ${business.name}` : `${step + 1} of ${total}`}
          </p>
          <h1
            ref={headingRef}
            tabIndex={-1}
            className="mt-2 text-[26px] leading-tight font-semibold tracking-tight outline-none sm:text-[32px]"
          >
            {step === 0 ? "What kind of business is it?" : question!.label}
          </h1>
          <p className="mt-2 text-fg-muted">
            {step === 0
              ? "This tells us how to read your sales files, so you don't have to set anything up."
              : question!.help}
          </p>

          {error ? (
            <div className="mt-6">
              <Notice tone="error">{error}</Notice>
            </div>
          ) : null}

          <div className="mt-8">
            {step === 0 ? (
              <IndustryPicker
                industries={industries}
                value={industryKey}
                note={String(answers[NOTE] ?? "")}
                onNote={(note) => setAnswers({ ...answers, [NOTE]: note })}
                onPick={(key, byPointer) => {
                  setIndustryKey(key);
                  const picked = industries.find((i) => i.key === key);
                  // A tap moves on; arrow keys only select.
                  if (byPointer && !needsNote(picked)) void advanceWith(key);
                }}
              />
            ) : (
              <QuestionInput
                question={question!}
                value={answers[question!.key]}
                onChange={(value, byPointer) => {
                  if (question!.type === "choice" && byPointer)
                    void advance({ key: question!.key, value });
                  else setAnswers({ ...answers, [question!.key]: value });
                }}
              />
            )}
          </div>

          <div className="mt-10 flex items-center gap-3">
            {step > 0 ? (
              <button
                type="button"
                className="btn btn-ghost px-3"
                onClick={() => setStep(step - 1)}
                disabled={busy}
              >
                <ArrowLeftIcon width={16} height={16} /> Back
              </button>
            ) : null}
            <button
              type="submit"
              className="btn btn-primary ml-auto min-h-11 px-5"
              disabled={!canContinue || busy}
              aria-busy={busy}
            >
              {busy ? <Spinner /> : null}
              {step === total - 1 ? "Finish" : "Continue"}
              {busy ? null : <ArrowRightIcon width={16} height={16} />}
            </button>
          </div>
        </form>

        <Summary
          businessName={business.name}
          industry={industry}
          questions={questions}
          answers={answers}
          step={step}
        />
      </main>
    </>
  );

  // Picking the industry by tap saves it straight away (the state update
  // above hasn't landed yet, so the key is passed in).
  async function advanceWith(key: string) {
    setBusy(true);
    setError("");
    const result = await workspaces.saveProfile(business.id, {
      industry: key,
      answers: {},
      complete: false,
    });
    setBusy(false);
    if (!result.ok) return setError(result.error);
    setStep(1);
  }
}

function defaultFor(q: ProfileQuestion): AnswerValue {
  return q.type === "multi" ? [] : null;
}

function Progress({ step, total }: { step: number; total: number }) {
  return (
    <div
      className="mx-auto mt-6 flex w-full max-w-5xl gap-1.5 px-4 sm:px-6"
      role="progressbar"
      aria-label="Setup progress"
      aria-valuemin={1}
      aria-valuemax={total}
      aria-valuenow={step + 1}
      aria-valuetext={`Step ${step + 1} of ${total}`}
    >
      {Array.from({ length: total }, (_, i) => (
        <span
          key={i}
          className={`h-1.5 flex-1 rounded-full transition-colors duration-300 motion-reduce:transition-none ${i <= step ? "bg-brand-600" : "bg-line"}`}
        />
      ))}
    </div>
  );
}

/** One option row: a real radio or checkbox, drawn large and tappable. */
function OptionRow({
  type,
  name,
  checked,
  onPick,
  icon,
  title,
  detail,
}: {
  type: "radio" | "checkbox";
  name: string;
  checked: boolean;
  onPick: (byPointer: boolean) => void;
  icon?: React.ReactNode;
  title: string;
  detail?: string;
}) {
  return (
    <label
      className={`group relative flex min-h-14 cursor-pointer items-center gap-4 rounded-xl border bg-surface px-4 py-3 transition has-focus-visible:ring-4 has-focus-visible:ring-(--ring) ${checked ? "border-brand-600 bg-brand-50/60 dark:bg-brand-900/20" : "border-line-strong hover:border-brand-400"}`}
    >
      <input
        type={type}
        name={name}
        checked={checked}
        onChange={() => undefined}
        // detail is 0 for clicks made by the keyboard (arrow keys, space).
        onClick={(event) => onPick(event.detail > 0)}
        className="sr-only"
      />
      {icon ? (
        <span
          className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-lg ${checked ? "bg-brand-600 text-white" : "bg-surface-muted text-fg-muted group-hover:text-brand-700 dark:group-hover:text-brand-300"}`}
        >
          {icon}
        </span>
      ) : null}
      <span className="min-w-0 flex-1">
        <span className="block font-medium">{title}</span>
        {detail ? <span className="block text-sm text-fg-muted">{detail}</span> : null}
      </span>
      <span
        aria-hidden="true"
        className={`flex h-5 w-5 shrink-0 items-center justify-center border ${type === "radio" ? "rounded-full" : "rounded-md"} ${checked ? "border-brand-600 bg-brand-600 text-white" : "border-line-strong text-transparent"}`}
      >
        <CheckIcon width={13} height={13} strokeWidth={3} />
      </span>
    </label>
  );
}

function IndustryPicker({
  industries,
  value,
  note,
  onNote,
  onPick,
}: {
  industries: IndustryChoice[];
  value: string;
  note: string;
  onNote: (note: string) => void;
  onPick: (key: string, byPointer: boolean) => void;
}) {
  const noteId = useId();
  return (
    <fieldset>
      <legend className="sr-only">What kind of business is it?</legend>
      <div className="grid gap-3 sm:grid-cols-2">
        {industries.map((i) => {
          const Icon = ICONS[i.icon] ?? DotsIcon;
          return (
            <OptionRow
              key={i.key}
              type="radio"
              name="industry"
              checked={value === i.key}
              onPick={(byPointer) => onPick(i.key, byPointer)}
              icon={<Icon width={22} height={22} />}
              title={i.label}
              detail={i.description}
            />
          );
        })}
      </div>
      {value === "other" ? (
        <label htmlFor={noteId} className="mt-5 flex flex-col gap-1.5">
          <span className="label">What does your business do?</span>
          <input
            id={noteId}
            className="input"
            value={note}
            maxLength={NOTE_MAX}
            autoFocus
            placeholder="For example: solar panel installation"
            onChange={(event) => onNote(event.target.value)}
          />
          <span className="hint">A few words is enough.</span>
        </label>
      ) : null}
    </fieldset>
  );
}

function QuestionInput({
  question,
  value,
  onChange,
}: {
  question: ProfileQuestion;
  value: AnswerValue | undefined;
  onChange: (value: AnswerValue, byPointer: boolean) => void;
}) {
  const id = useId();
  if (question.type === "choice" || question.type === "multi" || question.type === "boolean") {
    const options =
      question.type === "boolean"
        ? [
            { value: "true", label: "Yes" },
            { value: "false", label: "No" },
          ]
        : question.options;
    return (
      <fieldset>
        <legend className="sr-only">{question.label}</legend>
        <div className={`grid gap-3 ${options.length > 4 ? "sm:grid-cols-2" : ""}`}>
          {options.map((o) => {
            const checked =
              question.type === "multi"
                ? Array.isArray(value) && value.includes(o.value)
                : question.type === "boolean"
                  ? String(value) === o.value
                  : value === o.value;
            return (
              <OptionRow
                key={o.value}
                type={question.type === "multi" ? "checkbox" : "radio"}
                name={question.key}
                checked={checked}
                title={o.label}
                onPick={(byPointer) => {
                  if (question.type === "multi") onChange(toggle(question, value, o.value), false);
                  else if (question.type === "boolean") onChange(o.value === "true", false);
                  else onChange(o.value, byPointer);
                }}
              />
            );
          })}
        </div>
        {question.type === "multi" ? (
          <p className="mt-3 text-sm text-fg-muted">
            Not sure? Leave it and press Continue. You can change this later in Settings.
          </p>
        ) : null}
      </fieldset>
    );
  }
  return (
    <label htmlFor={id} className="flex flex-col gap-1.5">
      <span className="sr-only">{question.label}</span>
      <input
        id={id}
        className="input max-w-sm"
        type={question.type === "number" ? "number" : "text"}
        inputMode={question.type === "number" ? "decimal" : undefined}
        maxLength={200}
        value={value === null || value === undefined ? "" : String(value)}
        onChange={(event) =>
          onChange(
            question.type === "number"
              ? event.target.value === ""
                ? null
                : Number(event.target.value)
              : event.target.value,
            false,
          )
        }
      />
    </label>
  );
}

/** What we've understood so far, in plain words: why the questions matter. */
function Summary({
  businessName,
  industry,
  questions,
  answers,
  step,
}: {
  businessName: string;
  industry: IndustryChoice | undefined;
  questions: ProfileQuestion[];
  answers: Answers;
  step: number;
}) {
  const note = String(answers[NOTE] ?? "").trim();
  return (
    <aside
      aria-label="Your setup so far"
      className="hidden self-start rounded-2xl border border-line bg-surface-muted/60 p-5 lg:block"
    >
      <p className="font-semibold">{businessName}</p>
      <dl className="mt-4 flex flex-col gap-3 text-sm" aria-live="polite">
        <div>
          <dt className="text-fg-muted">Type of business</dt>
          <dd className="font-medium">
            {industry ? (note && needsNote(industry) ? capitalise(note) : industry.label) : "—"}
          </dd>
        </div>
        {industry
          ? questions.map((q, i) => (
              <div key={q.key} className={i + 1 > step ? "opacity-50" : undefined}>
                <dt className="text-fg-muted">{summaryLabel(q, industry)}</dt>
                <dd className="font-medium">
                  {i + 1 < step || (i + 1 === step && isAnswered(q, answers[q.key]))
                    ? answerText(q, answers[q.key])
                    : "—"}
                </dd>
              </div>
            ))
          : null}
      </dl>
      <p className="mt-5 border-t border-line pt-4 text-sm text-fg-muted">
        {industry
          ? `We'll read your files as ${industry.terms.items}, sales and costs, using the words you use.`
          : "Your answers tell us how to read your files. You can change them later."}
      </p>
    </aside>
  );
}
