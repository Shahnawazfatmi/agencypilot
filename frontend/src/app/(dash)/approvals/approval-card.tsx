"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";
import { approveRecommendation, rejectRecommendation } from "@/app/actions";
import { ActionMessage } from "@/components/client-ui";
import { AiDiagnosisBox } from "@/components/investigation-ui";
import { Badge, StatusIcon, btnPrimary, btnSecondary, input } from "@/components/ui";
import { dateTime, humanize, money, num, pct } from "@/lib/format";
import type { ActionState, GatewayResult, Recommendation } from "@/lib/types";

const ACTION_LABEL: Record<string, string> = {
  pause_adset: "Pause ad set",
  resume_adset: "Resume ad set",
  update_budget: "Change daily budget",
  advice: "Advice",
};

const KEY_METRICS = ["spend", "leads", "cpl", "target_cpl", "max_cpl", "baseline_cpl", "ctr", "frequency", "reviewed_leads", "qualified", "junk"];
const MONEY_KEYS = /spend|cpl|budget|cost/i;
const RATE_KEYS = /rate|ctr/i;

function formatMetric(key: string, value: unknown): string {
  if (typeof value !== "number") return value === null || value === undefined ? "–" : String(value);
  if (RATE_KEYS.test(key) && value <= 1) return pct(value);
  if (MONEY_KEYS.test(key)) return money(value);
  return num(value, Number.isInteger(value) ? 0 : 2);
}

function Evidence({ rec }: { rec: Recommendation }) {
  const all = Object.entries(rec.evidence?.metrics ?? {}).filter(([, v]) => typeof v !== "object");
  const metrics = KEY_METRICS.flatMap((k) => all.filter(([key]) => key === k));
  const rest = all.filter(([k]) => !KEY_METRICS.includes(k));
  const findings = rec.evidence?.findings ?? [];
  return (
    <div className="mt-3 grid gap-4 lg:grid-cols-2">
      {findings.length > 0 && (
        <div>
          <p className="mb-1 text-xs font-medium uppercase tracking-wide text-muted">Why</p>
          <ul className="space-y-1 text-sm">
            {findings.map((f) => (
              <li key={f.code}>
                <span className="font-medium">{f.title}.</span> <span className="text-muted">{f.detail}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {metrics.length > 0 && (
        <div>
          <p className="mb-1 text-xs font-medium uppercase tracking-wide text-muted">Evidence (calculated by code)</p>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm">
            {metrics.map(([k, v]) => (
              <div key={k} className="flex justify-between gap-2 border-b border-line/70 py-0.5">
                <dt className="text-muted">{humanize(k)}</dt>
                <dd className="tabular-nums">{formatMetric(k, v)}</dd>
              </div>
            ))}
          </dl>
          {rest.length > 0 && (
            <details className="mt-1 text-sm">
              <summary className="cursor-pointer text-muted">All numbers ({all.length})</summary>
              <dl className="mt-1 grid grid-cols-2 gap-x-4 gap-y-1">
                {rest.map(([k, v]) => (
                  <div key={k} className="flex justify-between gap-2 border-b border-line/70 py-0.5">
                    <dt className="text-muted">{humanize(k)}</dt>
                    <dd className="tabular-nums">{formatMetric(k, v)}</dd>
                  </div>
                ))}
              </dl>
            </details>
          )}
        </div>
      )}
    </div>
  );
}

function GatewayChecks({ result }: { result: GatewayResult }) {
  return (
    <details className="mt-2 text-sm" open={result.status !== "succeeded"}>
      <summary className="cursor-pointer text-muted">Safety Gateway checks ({result.checks.length})</summary>
      <ul className="mt-2 space-y-1">
        {result.checks.map((c) => (
          <li key={c.name} className="flex items-start gap-2">
            <StatusIcon tone={c.passed ? "good" : "critical"} className="mt-0.5 h-3.5 w-3.5" />
            <span>
              <span className="font-medium">{humanize(c.name)}</span>
              {c.detail && c.detail !== "ok" && <span className="text-muted"> — {c.detail}</span>}
            </span>
          </li>
        ))}
      </ul>
    </details>
  );
}

export function ApprovalCard({ rec, canApprove }: { rec: Recommendation; canApprove: boolean }) {
  const router = useRouter();
  const [pending, start] = useTransition();
  const [outcome, setOutcome] = useState<{ ok: boolean; message: string; result?: GatewayResult } | null>(null);
  const [rejecting, setRejecting] = useState(false);
  const [note, setNote] = useState("");
  const [rejectState, setRejectState] = useState<ActionState>(null);

  const p = rec.params as { daily_budget?: number; from_daily_budget?: number; change_percent?: number };
  const impact = rec.expected_daily_impact;

  return (
    <article className="rounded-lg border border-line bg-surface px-5 py-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="info">{ACTION_LABEL[rec.action_type] ?? rec.action_type}</Badge>
            <span className="text-sm text-muted">
              {rec.client}
              {rec.adset && <> · {rec.adset}</>}
            </span>
          </div>
          <h3 className="mt-1.5 text-base font-semibold">{rec.title}</h3>
          <p className="mt-0.5 text-sm text-muted">{rec.reason}</p>
          <div className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-sm">
            {rec.action_type === "update_budget" && p.daily_budget !== undefined && (
              <span>
                Daily budget <strong className="tabular-nums">{money((p.from_daily_budget ?? 0) / 100)}</strong> →{" "}
                <strong className="tabular-nums">{money(p.daily_budget / 100)}</strong>
                {p.change_percent !== undefined && <span className="text-muted"> ({p.change_percent > 0 ? "+" : ""}{p.change_percent}%)</span>}
              </span>
            )}
            {impact !== null && impact > 0 && (
              <span>
                Expected saving <strong className="tabular-nums">≈ {money(impact)}/day</strong>
              </span>
            )}
            {rec.expires_at && <span className="text-muted">Expires {dateTime(rec.expires_at)}</span>}
          </div>
        </div>

        {canApprove && !outcome && (
          <div className="flex shrink-0 gap-2">
            <button
              type="button"
              className={btnPrimary}
              disabled={pending}
              onClick={() =>
                start(async () => {
                  setOutcome(await approveRecommendation(rec.id));
                })
              }
            >
              {pending ? "Checking & applying…" : "Approve"}
            </button>
            <button type="button" className={btnSecondary} disabled={pending} onClick={() => setRejecting((v) => !v)}>
              Reject
            </button>
          </div>
        )}
      </div>

      {rec.ai_diagnosis && <AiDiagnosisBox d={rec.ai_diagnosis} />}

      <Evidence rec={rec} />

      {rejecting && !outcome && (
        <form
          className="mt-4 flex flex-wrap items-end gap-2 border-t border-line pt-4"
          onSubmit={(e) => {
            e.preventDefault();
            start(async () => setRejectState(await rejectRecommendation(rec.id, note)));
          }}
        >
          <div className="min-w-64 flex-1">
            <label htmlFor={`note-${rec.id}`} className="mb-1 block text-sm font-medium">
              Why reject? <span className="font-normal text-muted">(optional, helps tune the rules)</span>
            </label>
            <input id={`note-${rec.id}`} className={input} value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} />
          </div>
          <button type="submit" className={btnSecondary} disabled={pending}>
            {pending ? "Rejecting…" : "Confirm reject"}
          </button>
          <ActionMessage state={rejectState} />
        </form>
      )}

      {outcome && (
        <div className="mt-4 border-t border-line pt-4">
          <ActionMessage state={outcome} />
          {outcome.result && <GatewayChecks result={outcome.result} />}
          <button type="button" className={`${btnSecondary} mt-3`} onClick={() => router.refresh()}>
            Close
          </button>
        </div>
      )}
    </article>
  );
}

export function AdviceItem({ rec }: { rec: Recommendation }) {
  return (
    <li className="py-3 first:pt-0 last:pb-0">
      <div className="flex flex-wrap items-center gap-2 text-sm text-muted">
        <Badge tone="info">Advice</Badge>
        {rec.client}
        {rec.adset && <> · {rec.adset}</>}
      </div>
      <p className="mt-1 font-medium">{rec.title}</p>
      <p className="text-sm text-muted">{rec.reason}</p>
      {rec.ai_diagnosis && <AiDiagnosisBox d={rec.ai_diagnosis} />}
    </li>
  );
}
