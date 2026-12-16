"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, useTransition } from "react";
import { useFormStatus } from "react-dom";
import { NAV, navLinkClass } from "@/lib/nav";
import type { ActionState } from "@/lib/types";
import { btnPrimary, btnSecondary, btnDanger, StatusIcon } from "./ui";


export function NavLinks() {
  const path = usePathname();
  return (
    <nav className="flex flex-col gap-0.5" aria-label="Main">
      {NAV.map((item) => {
        const active = item.href === "/" ? path === "/" || path.startsWith("/clients") : path.startsWith(item.href);
        return (
          <Link
            key={item.href}
            href={item.href}
            aria-current={active ? "page" : undefined}
            className={navLinkClass(active)}
          >
            {item.label}
          </Link>
        );
      })}
    </nav>
  );
}

export function SubmitButton({ children, variant = "primary", pendingText }: { children: React.ReactNode; variant?: "primary" | "secondary" | "danger"; pendingText?: string }) {
  const { pending } = useFormStatus();
  const cls = variant === "primary" ? btnPrimary : variant === "danger" ? btnDanger : btnSecondary;
  return (
    <button type="submit" className={cls} disabled={pending}>
      {pending ? (pendingText ?? "Working…") : children}
    </button>
  );
}

export function ActionMessage({ state }: { state: ActionState }) {
  if (!state?.message) return null;
  return (
    <p role="status" className={`flex items-start gap-1.5 text-sm ${state.ok ? "text-good-text" : "text-critical-text"}`}>
      <StatusIcon tone={state.ok ? "good" : "critical"} className="mt-0.5 h-3.5 w-3.5" />
      <span>{state.message}</span>
    </p>
  );
}

/** A button that runs one server action, with an optional confirmation and an inline result. */
export function ActionButton({
  action,
  children,
  variant = "secondary",
  confirm,
  pendingText,
}: {
  action: () => Promise<ActionState>;
  children: React.ReactNode;
  variant?: "primary" | "secondary" | "danger";
  confirm?: string;
  pendingText?: string;
}) {
  const [pending, start] = useTransition();
  const [state, setState] = useState<ActionState>(null);
  const cls = variant === "primary" ? btnPrimary : variant === "danger" ? btnDanger : btnSecondary;
  return (
    <span className="inline-flex flex-col items-start gap-1">
      <button
        type="button"
        className={cls}
        disabled={pending}
        onClick={() => {
          if (confirm && !window.confirm(confirm)) return;
          start(async () => setState(await action()));
        }}
      >
        {pending ? (pendingText ?? "Working…") : children}
      </button>
      <ActionMessage state={state} />
    </span>
  );
}
