import Link from "next/link";
import { Suspense } from "react";
import { ConfidenceBadge, TOOL_LABEL, withNames } from "@/components/investigation-ui";
import { Badge, Card, PageHeader, Skeleton, btnSecondary } from "@/components/ui";
import { api } from "@/lib/api";
import { dateTime, humanize, num } from "@/lib/format";
import type { Investigation, InvestigationStep } from "@/lib/types";

export const metadata = { title: "AI investigation" };

type Props = { params: Promise<{ id: string }> };

export default function InvestigationPage({ params }: Props) {
  return (
    <Suspense fallback={<Skeleton rows={6} />}>
      <InvestigationView params={params} />
    </Suspense>
  );
}

/** Tool results are saved as compact JSON (cut at 4000 characters). Pretty-print when it parses. */
function prettyResult(raw: string, codes: Record<string, string> | undefined): string {
  const named = withNames(raw, codes);
  try {
    return JSON.stringify(JSON.parse(named), null, 1);
  } catch {
    return named;
  }
}

function Step({ s, codes }: { s: InvestigationStep; codes: Record<string, string> | undefined }) {
  const args = Object.entries(s.args ?? {}).filter(([k]) => k !== "evidence" && k !== "summary");
  const final = s.tool === "submit_diagnosis";
  return (
    <li className="relative border-l-2 border-line pb-5 pl-5 last:pb-0">
      <span className="absolute -left-[7px] top-1 h-3 w-3 rounded-full border-2 border-surface bg-accent" aria-hidden />
      <p className="text-sm">
        <span className="text-muted">Round {s.step} · </span>
        <span className="font-medium">{TOOL_LABEL[s.tool] ?? humanize(s.tool)}</span>
        {!final && args.length > 0 && (
          <span className="text-muted">
            {" "}
            ({args.map(([k, v]) => `${humanize(k).toLowerCase()}: ${withNames(String(v), codes)}`).join(", ")})
          </span>
        )}
      </p>
      {s.result && (
        <details className="mt-1 text-sm">
          <summary className="cursor-pointer text-muted">What it saw{s.truncated ? " (first part)" : ""}</summary>
          <pre className="mt-1 max-h-80 overflow-auto rounded-md bg-canvas p-3 text-xs leading-relaxed break-all whitespace-pre-wrap">
            {prettyResult(s.result, codes)}
            {s.truncated && "\n…"}
          </pre>
        </details>
      )}
    </li>
  );
}

async function InvestigationView({ params }: Props) {
  const { id } = await params;
  const inv = await api<Investigation>(`/investigations/${id}`);
  const codes = inv.codes;
  const target = inv.action_params?.target ? withNames(inv.action_params.target, codes) : null;
  const location = inv.recommended_action === "exclude_location" ? (inv.action_params?.location ?? null) : null;
  const usedCodes = Object.entries(codes ?? {}).filter(([code]) =>
    (inv.steps ?? []).some((s) => JSON.stringify(s).includes(code)),
  );

  return (
    <>
      <PageHeader
        title={`AI investigation: ${inv.adset ?? "ad set"}`}
        description={
          <>
            {inv.client} · {inv.trigger === "auto" ? "Started automatically" : "Asked by a person"} · {dateTime(inv.started_at)}
            {inv.trigger_codes.length > 0 && <> · Flagged for: {inv.trigger_codes.map((c) => humanize(c)).join(", ")}</>}
          </>
        }
        actions={
          <>
            <Link href={`/clients/${inv.client_id}`} className={btnSecondary}>
              Back to client
            </Link>
            <Link href="/investigations" className={btnSecondary}>
              All investigations
            </Link>
          </>
        }
      />

      <div className="grid gap-6 lg:grid-cols-5">
        <div className="space-y-6 lg:col-span-3">
          <Card title="Diagnosis">
            {inv.status === "failed" ? (
              <div className="flex items-center gap-2 text-sm">
                <Badge tone="critical">Failed</Badge>
                <span>{inv.error}</span>
              </div>
            ) : inv.status === "running" ? (
              <p className="text-sm text-muted">Still running…</p>
            ) : (
              <div className="space-y-4 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-lg font-semibold">{inv.root_cause_label}</span>
                  <ConfidenceBadge confidence={inv.confidence} />
                </div>
                <p>{inv.summary}</p>
                {inv.evidence.length > 0 && (
                  <div>
                    <p className="mb-1 text-xs font-medium uppercase tracking-wide text-muted">Evidence it found</p>
                    <ul className="list-disc space-y-1 pl-5">
                      {inv.evidence.map((e, i) => (
                        <li key={i}>{e}</li>
                      ))}
                    </ul>
                  </div>
                )}
                <dl className="grid gap-x-6 gap-y-2 sm:grid-cols-[auto_1fr]">
                  <dt className="text-muted">Suggested fix</dt>
                  <dd className="font-medium">
                    {inv.action_label}
                    {location && <span className="font-normal text-muted"> · {location}</span>}
                    {target && <span className="font-normal text-muted"> · {target}</span>}
                  </dd>
                  {inv.expected_impact && (
                    <>
                      <dt className="text-muted">Expected result</dt>
                      <dd>{inv.expected_impact}</dd>
                    </>
                  )}
                  {inv.watch_next && (
                    <>
                      <dt className="text-muted">Watch next</dt>
                      <dd>{inv.watch_next}</dd>
                    </>
                  )}
                  <dt className="text-muted">What happened</dt>
                  <dd>
                    {inv.outcome ?? "–"}
                    {inv.recommendation_id && (
                      <>
                        {" "}
                        <Link href={`/approvals?client=${inv.client_id}`} className="text-accent underline">
                          Open approvals
                        </Link>
                      </>
                    )}
                  </dd>
                </dl>
              </div>
            )}
          </Card>
        </div>

        <div className="space-y-6 lg:col-span-2">
          <Card
            title="How the agent worked"
            description="The AI chose each step itself, based on what it had seen so far. All tools are read-only."
          >
            {(inv.steps ?? []).length === 0 ? (
              <p className="text-sm text-muted">No steps recorded.</p>
            ) : (
              <ol>
                {(inv.steps ?? []).map((s, i) => (
                  <Step key={i} s={s} codes={codes} />
                ))}
              </ol>
            )}
          </Card>

          <Card title="Privacy and cost">
            <div className="space-y-3 text-sm">
              <p className="text-muted">
                The AI saw codes, not names, and never saw lead contact details. Names are shown here for you only.
              </p>
              {usedCodes.length > 0 && (
                <details>
                  <summary className="cursor-pointer text-muted">Codes used ({usedCodes.length})</summary>
                  <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
                    {usedCodes.map(([code, name]) => (
                      <div key={code} className="contents">
                        <dt className="font-mono text-xs">{code}</dt>
                        <dd>{name}</dd>
                      </div>
                    ))}
                  </dl>
                </details>
              )}
              <p className="tabular-nums">
                {num(inv.llm_calls)} AI call(s) · {num(inv.tool_calls)} tool call(s) · {num(inv.input_tokens)} input tokens (
                {num(inv.cached_input_tokens)} cached) · {num(inv.output_tokens)} output tokens
                {inv.model && <span className="text-muted"> · {inv.model}</span>}
              </p>
            </div>
          </Card>
        </div>
      </div>
    </>
  );
}
