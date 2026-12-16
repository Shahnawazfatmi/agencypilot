// Shared presentational pieces (server-safe: no hooks).
import type { ReactNode } from "react";

export function PageHeader({ title, description, actions }: { title: string; description?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {description && <p className="mt-1 max-w-3xl text-sm text-muted">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Card({
  title,
  description,
  actions,
  children,
  className = "",
}: {
  title?: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`rounded-lg border border-line bg-surface ${className}`}>
      {(title || actions) && (
        <header className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-5 py-4">
          <div>
            {title && <h2 className="text-base font-semibold">{title}</h2>}
            {description && <p className="mt-0.5 text-sm text-muted">{description}</p>}
          </div>
          {actions && <div className="flex items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className="px-5 py-4">{children}</div>
    </section>
  );
}

export type Tone = "good" | "warning" | "critical" | "info" | "neutral";

const toneClass: Record<Tone, string> = {
  good: "text-good-text",
  warning: "text-warning-text",
  critical: "text-critical-text",
  info: "text-accent",
  neutral: "text-muted",
};

const toneBg: Record<Tone, string> = {
  good: "bg-good-soft",
  warning: "bg-warning-soft",
  critical: "bg-critical-soft",
  info: "bg-accent-soft",
  neutral: "bg-canvas",
};

export function StatusIcon({ tone, className = "h-3.5 w-3.5" }: { tone: Tone; className?: string }) {
  const color = { good: "#0aac23", warning: "#fbb315", critical: "#dc3c3d", info: "#1f5fd1", neutral: "#8a8a8a" }[tone];
  return (
    <svg viewBox="0 0 16 16" className={`shrink-0 ${className}`} aria-hidden="true">
      <circle cx="8" cy="8" r="8" fill={color} />
      {tone === "good" && <path d="M4.5 8.2l2.2 2.2 4.8-4.8" stroke="#fff" strokeWidth="1.8" fill="none" strokeLinecap="round" />}
      {tone === "warning" && <path d="M8 4.2v4.6M8 11.3v.3" stroke="#0b0b0b" strokeWidth="1.8" strokeLinecap="round" />}
      {tone === "critical" && <path d="M5.4 5.4l5.2 5.2M10.6 5.4l-5.2 5.2" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" />}
      {tone === "info" && <path d="M8 7.2v4.4M8 4.6v.3" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" />}
      {tone === "neutral" && <path d="M5 8h6" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" />}
    </svg>
  );
}

/** Status = icon + label (+ soft background). Colour never carries the meaning alone. */
export function Badge({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs font-medium ${toneBg[tone]} ${toneClass[tone]}`}>
      <StatusIcon tone={tone} className="h-3 w-3" />
      {children}
    </span>
  );
}

export type Delta = { text: string; tone: "good" | "bad" | "neutral" };

/** Stat tile: label · value · optional delta vs a named period. */
export function StatTile({ label, value, delta, hint }: { label: string; value: string; delta?: Delta | null; hint?: ReactNode }) {
  const deltaClass = delta?.tone === "good" ? "text-good-text" : delta?.tone === "bad" ? "text-critical-text" : "text-muted";
  return (
    <div className="rounded-lg border border-line bg-surface px-4 py-3">
      <div className="text-sm text-muted">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums">{value}</div>
      {(delta || hint) && (
        <div className="mt-1 flex flex-wrap items-center gap-x-2 text-xs">
          {delta && <span className={`font-medium ${deltaClass}`}>{delta.text}</span>}
          {hint && <span className="text-muted">{hint}</span>}
        </div>
      )}
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rounded-lg border border-dashed border-baseline bg-surface px-6 py-10 text-center">
      <p className="font-medium">{title}</p>
      {children && <div className="mx-auto mt-1 max-w-xl text-sm text-muted">{children}</div>}
    </div>
  );
}

export function ErrorNote({ title = "Something went wrong", message }: { title?: string; message: string }) {
  return (
    <div role="alert" className="flex gap-2 rounded-lg border border-critical/30 bg-critical-soft px-4 py-3 text-sm text-critical-text">
      <StatusIcon tone="critical" className="mt-0.5 h-4 w-4" />
      <div>
        <p className="font-medium">{title}</p>
        <p>{message}</p>
      </div>
    </div>
  );
}

export function Skeleton({ rows = 4 }: { rows?: number }) {
  return (
    <div className="animate-pulse space-y-3" aria-label="Loading">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        {Array.from({ length: 5 }).map((_, i) => (
          <div key={i} className="h-24 rounded-lg bg-line/70" />
        ))}
      </div>
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="h-12 rounded-lg bg-line/60" />
      ))}
    </div>
  );
}

export const th = "px-3 py-2 text-left text-xs font-medium uppercase tracking-wide text-muted";
export const thNum = "px-3 py-2 text-right text-xs font-medium uppercase tracking-wide text-muted";
export const td = "px-3 py-2.5 align-top";
export const tdNum = "px-3 py-2.5 text-right align-top tabular-nums";

export const btn =
  "inline-flex items-center justify-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium transition disabled:cursor-not-allowed disabled:opacity-50";
export const btnPrimary = `${btn} bg-accent text-white hover:bg-accent-hover`;
export const btnSecondary = `${btn} border border-line bg-surface text-ink hover:bg-canvas`;
export const btnDanger = `${btn} border border-critical/40 bg-surface text-critical-text hover:bg-critical-soft`;
export const input =
  "w-full rounded-md border border-baseline bg-surface px-3 py-1.5 text-sm placeholder:text-faint focus:border-accent focus:outline-none";
export const label = "mb-1 block text-sm font-medium";
