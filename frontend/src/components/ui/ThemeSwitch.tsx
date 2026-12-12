"use client";

import { useSyncExternalStore } from "react";
import { readTheme, setTheme, subscribeTheme, type Theme } from "@/lib/theme";
import { MonitorIcon, MoonIcon, SunIcon } from "./icons";

/** The current choice. The server render (and hydration) assume "system". */
export function useTheme(): Theme {
  return useSyncExternalStore(subscribeTheme, readTheme, () => "system");
}

const OPTIONS: { value: Theme; label: string; icon: typeof SunIcon }[] = [
  { value: "light", label: "Light", icon: SunIcon },
  { value: "dark", label: "Dark", icon: MoonIcon },
  { value: "system", label: "Same as device", icon: MonitorIcon },
];

/**
 * Light / dark / same-as-device switch. `compact` shows icons only (for
 * headers); otherwise each option has its label too.
 */
export function ThemeSwitch({ compact = false }: { compact?: boolean }) {
  const theme = useTheme();
  return (
    <div
      role="radiogroup"
      aria-label="Colour theme"
      className="inline-flex items-center gap-0.5 rounded-lg border border-line bg-surface-muted p-0.5"
    >
      {OPTIONS.map(({ value, label, icon: Icon }) => {
        const checked = theme === value;
        return (
          <button
            key={value}
            type="button"
            role="radio"
            aria-checked={checked}
            aria-label={compact ? label : undefined}
            title={label}
            onClick={() => setTheme(value)}
            className={`inline-flex items-center gap-1.5 rounded-md text-xs font-medium transition focus-visible:ring-4 focus-visible:ring-(--ring) focus-visible:outline-none ${
              compact ? "p-1.5" : "px-3 py-1.5"
            } ${
              checked
                ? "bg-surface text-fg shadow-xs ring-1 ring-line"
                : "text-fg-muted hover:text-fg"
            }`}
          >
            <Icon width={16} height={16} />
            {compact ? null : label}
          </button>
        );
      })}
    </div>
  );
}
