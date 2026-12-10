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

// The usual currency for common time zones, to pre-fill a new business.
const ZONE_CURRENCY: Record<string, string> = {
  "Africa/Lagos": "NGN",
  "Africa/Accra": "GHS",
  "Africa/Nairobi": "KES",
  "Africa/Johannesburg": "ZAR",
  "Africa/Cairo": "EGP",
  "Europe/London": "GBP",
  "Asia/Dubai": "AED",
  "Asia/Kolkata": "INR",
  "Asia/Calcutta": "INR",
  "America/Toronto": "CAD",
  "America/Vancouver": "CAD",
};
const EURO_ZONES =
  /^Europe\/(Amsterdam|Athens|Berlin|Brussels|Dublin|Helsinki|Lisbon|Luxembourg|Madrid|Paris|Rome|Vienna|Bratislava|Ljubljana|Tallinn|Riga|Vilnius|Valletta|Zagreb)$/;

export function guessCurrency(zone: string): string {
  if (ZONE_CURRENCY[zone]) return ZONE_CURRENCY[zone];
  if (EURO_ZONES.test(zone)) return "EUR";
  if (/^America\/(New_York|Chicago|Denver|Los_Angeles|Phoenix|Anchorage|Detroit)$/.test(zone))
    return "USD";
  return "NGN";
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
  compact = false,
}: {
  initial?: Partial<BusinessFields>;
  submitLabel: string;
  onSubmit: (fields: BusinessFields) => Promise<ApiResult<Business>>;
  onSaved: (business: Business) => void;
  disabled?: boolean;
  /** New business: ask only for the name; currency and time zone are
   * guessed from the device and shown with a "Change" link. */
  compact?: boolean;
}) {
  const zones = useMemo(() => timeZones(), []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const defaultZone = initial?.timezone ?? browserTimeZone();
  const zone = zones.includes(defaultZone) ? defaultZone : "UTC";
  const defaultCurrency = initial?.currency ?? guessCurrency(zone);
  const [showMore, setShowMore] = useState(!compact);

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
        {showMore ? null : (
          <p className="text-sm text-fg-muted">
            Money in <span className="font-medium text-fg">{defaultCurrency}</span>, dates in{" "}
            <span className="font-medium text-fg">{zone.replace(/_/g, " ")}</span> time.{" "}
            <button type="button" className="link" onClick={() => setShowMore(true)}>
              Change
            </button>
            <input type="hidden" name="currency" value={defaultCurrency} />
            <input type="hidden" name="timezone" value={zone} />
          </p>
        )}
        {showMore ? (
          <>
            <Field
              label="Currency"
              name="currency"
              required
              minLength={3}
              maxLength={3}
              list="currency-options"
              defaultValue={defaultCurrency}
              hint="Three-letter code, such as NGN, GBP or USD. Reports show money in this currency."
            />
            <datalist id="currency-options">
              {COMMON_CURRENCIES.map((c) => (
                <option key={c} value={c} />
              ))}
            </datalist>
            <label className="flex flex-col gap-1.5">
              <span className="label">Time zone</span>
              <select name="timezone" defaultValue={zone} className="input">
                {zones.map((z) => (
                  <option key={z} value={z}>
                    {z}
                  </option>
                ))}
              </select>
              <span className="hint">Dates in your uploads are read in this time zone.</span>
            </label>
          </>
        ) : null}
        {disabled ? null : (
          <SubmitButton busy={busy} full={false}>
            {submitLabel}
          </SubmitButton>
        )}
      </fieldset>
    </form>
  );
}
