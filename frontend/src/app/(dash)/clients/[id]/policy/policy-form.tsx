"use client";

import { useActionState } from "react";
import { savePolicy } from "@/app/actions";
import { ActionMessage, SubmitButton } from "@/components/client-ui";
import { input } from "@/components/ui";
import type { Policy } from "@/lib/types";

type Field = { path: string; label: string; help?: string; unit?: string; step?: string; kind?: "number" | "boolean" | "text" };

const SECTIONS: { title: string; description: string; fields: Field[] }[] = [
  {
    title: "Targets",
    description: "What good looks like for this client, in rupees.",
    fields: [
      { path: "performance.target_cpl", label: "Target cost per lead", unit: "₹", help: "The cost per lead you are happy with." },
      { path: "performance.max_cpl", label: "Maximum cost per lead", unit: "₹", help: "Above this (with enough data) an ad set is a problem." },
      { path: "performance.target_qualified_cpl", label: "Target cost per qualified lead", unit: "₹", help: "Optional. Used once sales reviews leads." },
      { path: "daily_spend_limit", label: "Daily spend limit", unit: "₹", help: "Optional cap on the sum of all active ad set budgets. Increases above it are blocked." },
    ],
  },
  {
    title: "Enough data before acting",
    description: "Stops the agents from judging too early.",
    fields: [
      { path: "performance.min_spend_before_action", label: "Minimum spend before any action", unit: "₹" },
      { path: "performance.min_leads_for_cpl_decision", label: "Minimum leads to judge cost per lead", step: "1" },
      { path: "performance.evaluation_window_days", label: "Look-back window", unit: "days", step: "1", help: "3 to 30 days." },
      { path: "performance.min_reviewed_leads_for_quality", label: "Minimum reviewed leads to judge quality", step: "1" },
    ],
  },
  {
    title: "What counts as a problem",
    description: "Thresholds the performance monitor uses.",
    fields: [
      { path: "performance.cpl_spike_percent", label: "Cost-per-lead spike", unit: "% rise vs previous period" },
      { path: "performance.pause_when_cpl_above_max_percent", label: "Suggest pause when cost per lead reaches", unit: "% of maximum" },
      { path: "performance.scale_when_cpl_below_target_percent", label: "Efficient when cost per lead is below", unit: "% of target" },
      { path: "performance.fatigue_frequency", label: "Creative fatigue: frequency above", step: "0.1" },
      { path: "performance.fatigue_ctr_drop_percent", label: "Creative fatigue: click-rate drop", unit: "%" },
      { path: "performance.max_junk_rate_percent", label: "Too much junk: junk leads above", unit: "% of reviewed" },
    ],
  },
  {
    title: "Budget change limits",
    description: "Hard limits the Safety Gateway enforces on every approved change.",
    fields: [
      { path: "budget.max_increase_percent", label: "Largest increase per change", unit: "%", help: "Up to 50%." },
      { path: "budget.max_decrease_percent", label: "Largest cut per change", unit: "%", help: "Up to 90%." },
      { path: "budget.max_actions_per_day", label: "Most changes per day", step: "1" },
      { path: "budget.cooldown_hours", label: "Wait between changes to the same ad set", unit: "hours", step: "1" },
      { path: "budget.min_daily_budget", label: "Never cut a budget below", unit: "₹/day" },
    ],
  },
  {
    title: "Leads",
    description: "How the lead quality agent checks incoming leads.",
    fields: [
      { path: "leads.duplicate_window_days", label: "Treat as duplicate if seen within", unit: "days", step: "1" },
      { path: "leads.allowed_cities", label: "Cities you serve", kind: "text", help: "Comma separated. Leads from other cities are flagged. Empty = any city." },
      { path: "leads.phone_country", label: "Phone number country", kind: "text", help: "Two-letter code, e.g. IN." },
    ],
  },
  {
    title: "Locations",
    description: "When one region inside an ad set is flagged as much worse than the rest of that ad set.",
    fields: [
      { path: "locations.enabled", label: "Check results by location", kind: "boolean" },
      { path: "locations.min_spend_per_location", label: "Judge a location only after spending", unit: "₹ in the window" },
      { path: "locations.cpl_ratio_to_flag", label: "Flag when its cost per lead is at least", unit: "× the rest of the ad set", step: "0.1", help: "1.2 to 10." },
      { path: "locations.protected_locations", label: "Never suggest excluding", kind: "text", help: "Comma separated, e.g. the state where the project is." },
    ],
  },
  {
    title: "Safety switches",
    description: "Every change still needs a person to approve it (required in this version).",
    fields: [
      { path: "safety.automation_enabled", label: "Agents may analyse and suggest for this client", kind: "boolean" },
      { path: "safety.allow_adset_pause", label: "Allow pausing ad sets", kind: "boolean" },
      { path: "safety.allow_budget_changes", label: "Allow budget changes", kind: "boolean" },
      { path: "safety.allow_adset_resume", label: "Allow resuming paused ad sets", kind: "boolean" },
      { path: "safety.kill_switch", label: "Emergency stop for this client (blocks every change)", kind: "boolean" },
    ],
  },
];

function read(policy: Policy, path: string): unknown {
  return path.split(".").reduce<unknown>((o, k) => (o as Record<string, unknown> | null)?.[k], policy);
}

export function PolicyForm({ clientId, policy, canEdit }: { clientId: string; policy: Policy; canEdit: boolean }) {
  const [state, action] = useActionState(savePolicy.bind(null, clientId), null);
  return (
    <form action={action} className="space-y-6">
      {!canEdit && <p className="text-sm text-muted">Only owners and admins can change rules. You can view them.</p>}
      <fieldset disabled={!canEdit} className="space-y-6">
        {SECTIONS.map((s) => (
          <section key={s.title} className="rounded-lg border border-line bg-surface">
            <header className="border-b border-line px-5 py-3">
              <h2 className="text-base font-semibold">{s.title}</h2>
              <p className="text-sm text-muted">{s.description}</p>
            </header>
            <div className="grid gap-x-8 gap-y-4 px-5 py-4 md:grid-cols-2">
              {s.fields.map((f) => {
                const value = read(policy, f.path);
                const id = f.path.replace(/\./g, "-");
                if (f.kind === "boolean") {
                  return (
                    <label key={f.path} htmlFor={id} className="flex items-start gap-2 text-sm">
                      <input
                        id={id}
                        name={f.path}
                        type="checkbox"
                        defaultChecked={state?.values ? state.values[f.path] === "on" : Boolean(value)}
                        className="mt-0.5 h-4 w-4 accent-accent"
                      />
                      <span>{f.label}</span>
                    </label>
                  );
                }
                const text = Array.isArray(value) ? value.join(", ") : value === null || value === undefined ? "" : String(value);
                return (
                  <div key={f.path}>
                    <label htmlFor={id} className="mb-1 block text-sm font-medium">
                      {f.label}
                      {f.unit && <span className="font-normal text-muted"> ({f.unit})</span>}
                    </label>
                    <input
                      id={id}
                      name={f.path}
                      type={f.kind === "text" ? "text" : "number"}
                      step={f.step ?? "any"}
                      min={f.kind === "text" ? undefined : 0}
                      defaultValue={state?.values?.[f.path] ?? text}
                      className={input}
                    />
                    {f.help && <p className="mt-1 text-xs text-muted">{f.help}</p>}
                  </div>
                );
              })}
            </div>
          </section>
        ))}
      </fieldset>
      {canEdit && (
        <div className="sticky bottom-0 flex items-center gap-4 border-t border-line bg-canvas/95 py-3 backdrop-blur">
          <SubmitButton pendingText="Saving…">Save rules</SubmitButton>
          <ActionMessage state={state} />
        </div>
      )}
    </form>
  );
}
