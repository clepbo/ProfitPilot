/** The ProfitPilot mark: a rising line in a rounded square, plus the name. */
export function LogoMark({ className = "h-8 w-8" }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={className} aria-hidden="true" focusable="false">
      <rect width="32" height="32" rx="8" fill="#059669" />
      <path
        d="M8 21.5 13.5 16l3.5 3.5L24 12.5"
        fill="none"
        stroke="#fff"
        strokeWidth="2.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M19.5 12.5H24V17"
        fill="none"
        stroke="#fff"
        strokeWidth="2.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function Logo({ tone = "default" }: { tone?: "default" | "light" }) {
  return (
    <span className="inline-flex items-center gap-2.5">
      <LogoMark />
      <span
        className={`text-[17px] font-semibold tracking-tight ${tone === "light" ? "text-white" : "text-fg"}`}
      >
        ProfitPilot
      </span>
    </span>
  );
}
