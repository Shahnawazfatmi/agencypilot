import Link from "next/link";
import { Suspense } from "react";
import { runAgents, writeDailyReport } from "@/app/actions";
import { ActionButton } from "@/components/client-ui";
import { ReportText } from "@/components/report-text";
import { Badge, Card, EmptyState, PageHeader, Skeleton, StatTile, btnSecondary, td, tdNum, th, thNum, type Delta, type Tone } from "@/components/ui";
import { api, APPROVER_ROLES, getMe } from "@/lib/api";
import { change, dateTime, money, moneyCompact, num, pct, shortDate } from "@/lib/format";
import type { Client, Finding, Performance, Report } from "@/lib/types";

export const metadata = { title: "Client" };

type Props = { params: Promise<{ id: string }>; searchParams: Promise<{ days?: string }> };

const SEVERITY: Record<Finding["severity"], Tone> = { critical: "critical", warning: "warning", info: "info", positive: "good" };
const WINDOWS = [7, 14, 30];

export default function ClientPage({ params, searchParams }: Props) {
  return (
    <Suspense fallback={<Skeleton rows={6} />}>
      <ClientView params={params} searchParams={searchParams} />
    </Suspense>
  );
}

/** Delta vs previous period. "lower" = lower is better (cost per lead); "neutral" = no judgement (spend). */
function delta(cur: number | null | undefined, prev: number | null | undefined, better: "higher" | "lower" | "neutral" = "higher"): Delta | null {
  const c = change(cur, prev);
  if (c === null || !Number.isFinite(c)) return null;
  if (Math.abs(c) < 0.005) return { text: "Same as previous period", tone: "neutral" };
  const text = `${c > 0 ? "▲" : "▼"} ${Math.abs(c * 100).toFixed(0)}% vs previous`;
  if (better === "neutral" || Math.abs(c) < 0.03) return { text, tone: "neutral" };
  const improved = better === "lower" ? c < 0 : c > 0;
  return { text, tone: improved ? "good" : "bad" };
}

async function ClientView({ params, searchParams }: Props) {
  const { id } = await params;
  const { days: rawDays } = await searchParams;
  const days = WINDOWS.includes(Number(rawDays)) ? Number(rawDays) : 7;

  const [me, client, perf, reports] = await Promise.all([
    getMe(),
    api<Client>(`/clients/${id}`),
    api<Performance>(`/clients/${id}/performance?days=${days}`),
    api<Report[]>(`/clients/${id}/reports?limit=1`),
  ]);
  const canAct = APPROVER_ROLES.includes(me.role);
  const t = perf.totals;
  const b = perf.baseline_totals;
  const lastSync = client.ad_accounts?.map((a) => a.last_synced_at).filter(Boolean).sort().at(-1) ?? null;
  const report = reports[0];

  return (
    <>
      <PageHeader
        title={client.name}
        description={
          <>
            {client.industry && <>{client.industry} · </>}
            {client.ad_accounts?.length ? `${client.ad_accounts.length} ad account(s)` : "No ad account linked"} · Last sync {dateTime(lastSync)}
            {client.policy_version ? ` · Rules v${client.policy_version}` : ""}
          </>
        }
        actions={
          <>
            <Link href={`/clients/${id}/policy`} className={btnSecondary}>
              Rules
            </Link>
            <Link href={`/leads?client=${id}`} className={btnSecondary}>
              Leads
            </Link>
            <Link href={`/approvals?client=${id}`} className={btnSecondary}>
              Approvals
            </Link>
            {canAct && (
              <ActionButton action={runAgents.bind(null, id)} variant="primary" pendingText="Syncing & analysing…">
                Run agents now
              </ActionButton>
            )}
          </>
        }
      />

      <div className="mb-4 flex items-center gap-1 text-sm" role="group" aria-label="Time window">
        <span className="mr-2 text-muted">
          {shortDate(perf.window.start)} – {shortDate(perf.window.end)}
        </span>
        {WINDOWS.map((d) => (
          <Link
            key={d}
            href={`/clients/${id}?days=${d}`}
            aria-current={d === days ? "page" : undefined}
            className={`rounded-md px-2.5 py-1 ${d === days ? "bg-accent-soft font-medium text-accent" : "text-muted hover:bg-surface"}`}
          >
            {d} days
          </Link>
        ))}
      </div>

      <div className="space-y-6">
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
          <StatTile label="Spend" value={moneyCompact(t.spend)} delta={delta(t.spend, b.spend, "neutral")} />
          <StatTile label="Leads (Meta)" value={num(t.leads)} delta={delta(t.leads, b.leads)} />
          <StatTile label="Cost per lead" value={money(t.cpl)} delta={delta(t.cpl, b.cpl, "lower")} hint={`target ${money(perf.targets.target_cpl)}`} />
          <StatTile
            label="Cost per qualified lead"
            value={money(t.qualified_cpl)}
            delta={delta(t.qualified_cpl, b.qualified_cpl, "lower")}
            hint={t.reviewed ? `${num(t.qualified)} of ${num(t.reviewed)} reviewed qualified` : "review leads to see this"}
          />
          <StatTile label="Click-through rate" value={pct(t.ctr, 2)} delta={delta(t.ctr, b.ctr)} />
        </div>

        <Card title="Ad sets" description="What each agent sees. Findings use your rules; ad sets in Meta's learning phase are left alone.">
          {perf.adsets.length === 0 ? (
            <EmptyState title="No ad set data in this window">Link an ad account in Settings, then run a sync.</EmptyState>
          ) : (
            <div className="-mx-5 -my-4 overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="border-b border-line">
                  <tr>
                    <th className={th}>Ad set</th>
                    <th className={thNum}>Budget/day</th>
                    <th className={thNum}>Spend</th>
                    <th className={thNum}>Leads</th>
                    <th className={thNum}>CPL</th>
                    <th className={thNum}>CTR</th>
                    <th className={thNum}>Freq.</th>
                    <th className={thNum}>Qualified</th>
                    <th className={th}>Findings</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {perf.adsets.map((a) => {
                    const active = (a.effective_status ?? a.status) === "ACTIVE";
                    const learning = (a.learning_status ?? "").toUpperCase() === "LEARNING";
                    return (
                      <tr key={a.adset_id}>
                        <td className={td}>
                          <div className="font-medium">{a.name}</div>
                          <div className="text-xs text-muted">
                            {a.campaign_name ?? "–"} · {active ? "Active" : "Paused"}
                            {learning && " · Learning"}
                          </div>
                        </td>
                        <td className={tdNum}>{money(a.daily_budget)}</td>
                        <td className={tdNum}>{money(a.spend)}</td>
                        <td className={tdNum}>{num(a.leads)}</td>
                        <td className={tdNum}>
                          {money(a.cpl)}
                          {a.baseline?.cpl != null && <div className="text-xs text-muted">was {money(a.baseline.cpl)}</div>}
                        </td>
                        <td className={tdNum}>{pct(a.ctr, 2)}</td>
                        <td className={tdNum}>{num(a.frequency, 1)}</td>
                        <td className={tdNum}>
                          {a.reviewed ? `${a.qualified}/${a.reviewed}` : "–"}
                          {a.junk_rate != null && a.reviewed > 0 && <div className="text-xs text-muted">{pct(a.junk_rate, 0)} junk</div>}
                        </td>
                        <td className={`${td} min-w-56`}>
                          {a.findings.length === 0 ? (
                            <span className="text-muted">Nothing unusual</span>
                          ) : (
                            <ul className="space-y-1">
                              {a.findings.map((f) => (
                                <li key={f.code} title={f.detail}>
                                  <Badge tone={SEVERITY[f.severity]}>{f.title.replace(`${a.name}: `, "").replace(`${a.name} `, "")}</Badge>
                                </li>
                              ))}
                            </ul>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Card>

        <Card
          title="Daily summary"
          description={
            report
              ? `For ${shortDate(report.report_date)} · ${report.generated_by === "llm" ? "written by AI from the numbers above" : "template (no AI used)"}`
              : "Sent every morning. Numbers come from code; AI only writes the words."
          }
          actions={
            canAct && (
              <ActionButton action={writeDailyReport.bind(null, id)} pendingText="Writing…">
                Write summary now
              </ActionButton>
            )
          }
        >
          {report ? <ReportText text={report.text} /> : <p className="text-sm text-muted">No summary yet.</p>}
        </Card>
      </div>
    </>
  );
}
