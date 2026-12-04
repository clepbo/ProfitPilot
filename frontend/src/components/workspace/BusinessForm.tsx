"use client";

import { useMemo, useState } from "react";
import type { ApiResult, Business, BusinessFields } from "@/lib/api";
import { Field, Notice, SubmitButton } from "../auth/ui";

const COMMON_CURRENCIES = [
  "NGN",
  "GHS",
  "KES",
  "ZAR",
  "EGP",
  "USD",
  "GBP",
  "EUR",
  "CAD",
  "AED",
  "INR",
];

function timeZones(): string[] {
  try {
    // Browsers leave "UTC" out of their list of canonical zones.
    return ["UTC", ...Intl.supportedValuesOf("timeZone").filter((z) => z !== "UTC")];
  } catch {
    return ["UTC"];
  }
}

export function browserTimeZone(): string {
  try {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
    return zone === "Etc/UTC" ? "UTC" : zone;
  } catch {
    return "UTC";
  }
}

/** Name, currency and time zone. Used to create a business and to edit it. */
export function BusinessForm({
  initial,
  submitLabel,
  onSubmit,
  onSaved,
  disabled = false,
}: {
  initial?: Partial<BusinessFields>;
  submitLabel: string;
  onSubmit: (fields: BusinessFields) => Promise<ApiResult<Business>>;
  onSaved: (business: Business) => void;
  disabled?: boolean;
}) {
  const zones = useMemo(() => timeZones(), []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const defaultZone = initial?.timezone ?? browserTimeZone();

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    setSaved(false);
    const result = await onSubmit({
      name: String(form.get("name") ?? ""),
      currency: String(form.get("currency") ?? "").toUpperCase(),
      timezone: String(form.get("timezone") ?? ""),
    });
    setBusy(false);
    if (result.ok) {
      setSaved(true);
      onSaved(result.data);
    } else setError(result.error);
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      {error ? <Notice tone="error">{error}</Notice> : null}
      {saved && initial ? <Notice tone="success">Saved.</Notice> : null}
      <fieldset disabled={disabled} className="flex flex-col gap-4">
        <Field
          label="Business name"
          name="name"
          required
          maxLength={120}
          defaultValue={initial?.name ?? ""}
        />
        <Field
          label="Currency"
          name="currency"
          required
          minLength={3}
          maxLength={3}
          list="currency-options"
          defaultValue={initial?.currency ?? "NGN"}
          hint="Three-letter code, such as NGN, GBP or USD. Reports show money in this currency."
        />
        <datalist id="currency-options">
          {COMMON_CURRENCIES.map((c) => (
            <option key={c} value={c} />
          ))}
        </datalist>
        <label className="flex flex-col gap-1 text-sm">
          <span className="font-medium">Time zone</span>
          <select
            name="timezone"
            defaultValue={zones.includes(defaultZone) ? defaultZone : "UTC"}
            className="rounded-md border border-slate-300 bg-transparent px-3 py-2 text-base dark:border-slate-700"
          >
            {zones.map((z) => (
              <option key={z} value={z}>
                {z}
              </option>
            ))}
          </select>
          <span className="text-xs opacity-60">
            Dates in your uploads are read in this time zone.
          </span>
        </label>
        {disabled ? null : <SubmitButton busy={busy}>{submitLabel}</SubmitButton>}
      </fieldset>
    </form>
  );
}
