"use client";

import { useId, useState } from "react";

/** Password input with a Show/Hide toggle, so people can check what they typed. */
export function PasswordField({
  label,
  hint,
  ...input
}: { label: string; hint?: string } & Omit<React.InputHTMLAttributes<HTMLInputElement>, "type">) {
  const [visible, setVisible] = useState(false);
  const id = useId();
  return (
    <div className="flex flex-col gap-1 text-sm">
      <label htmlFor={id} className="font-medium">
        {label}
      </label>
      <div className="relative">
        <input
          id={id}
          type={visible ? "text" : "password"}
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          className="w-full rounded-md border border-slate-300 bg-transparent py-2 pr-16 pl-3 text-base outline-none focus:border-slate-900 focus:ring-2 focus:ring-slate-900/10 dark:border-slate-700 dark:focus:border-slate-200"
          {...input}
        />
        <button
          type="button"
          onClick={() => setVisible((v) => !v)}
          aria-label={visible ? `Hide ${label.toLowerCase()}` : `Show ${label.toLowerCase()}`}
          aria-pressed={visible}
          aria-controls={id}
          className="absolute inset-y-0 right-0 px-3 text-xs font-medium opacity-70 hover:opacity-100"
        >
          {visible ? "Hide" : "Show"}
        </button>
      </div>
      {hint ? <span className="text-xs opacity-60">{hint}</span> : null}
    </div>
  );
}
