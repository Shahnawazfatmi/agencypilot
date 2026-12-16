import Link from "next/link";
import { Suspense } from "react";
import { investigateAdset, runAgents, writeDailyReport } from "@/app/actions";
import { ActionButton } from "@/components/client-ui";
import { ConfidenceBadge } from "@/components/investigation-ui";
import { ReportText } from "@/components/report-text";
import { Badge, Card, EmptyState, PageHeader, Skeleton, StatTile, btnSecondary, td, tdNum, th, thNum, type Delta, type Tone } from "@/components/ui";
import { api, APPROVER_ROLES, getMe } from "@/lib/api";
import { change, dateTime, money, moneyCompact, num, pct, shortDate } from "@/lib/format";
import type { AdSetPerf, Client, Finding, Investigation, InvestigatorStatus, Performance, Report } from "@/lib/types";

export const metadata = { title: "Client" };

type Props = { params: Promise<{ id: string }>; searchParams: Promise<{ days?: string }> };

const SEVERITY: Record<Finding["severity"], Tone> = { critical: "critical", warning: "warning", info: "info", positive: "good" };
const WINDOWS = [7, 14, 30];
const PROBLEM: Finding["severity"][] = ["critical", "warning"];

/** Latest AI investigation of this ad set, and a button to start one when something is wrong. */
function AiCell({ a, inv, clientId, canInvestigate }: { a: AdSetPerf; inv?: Investigation; clientId: string; canInvestigate: boolean }) {
  const hasProblem = a.findings.some((f) => PROBLEM.includes(f.severity));
  return (
    <div className="mt-2 space-y-1.5 text-xs">
      {inv && (
        <Link href={`/investigations/${inv.id}`} className="flex flex-wrap items-center gap-1.5 text-accent hover:underline">
          {inv.status === "completed" ? (
            <>
              <span>
                AI: {inv.root_cause_label}
                {inv.action_label && <> → {inv.action_label}</>}
              </span>
              <ConfidenceBadge confidence={inv.confidence} />
            </>
          ) : inv.status === "failed" ? (
            <span>AI investigation failed</span>
          ) : (
            <span>AI investigating…</span>
          )}
        </Link>
      )}
      {inv && <div className="text-muted">{inv.trigger === "auto" ? "Checked automatically" : "Checked"} {dateTime(inv.started_at)}</div>}
      {canInvestigate && hasProblem && (
        <ActionButton action={investigateAdset.bind(null, clientId, a.adset_id)} pendingText="AI investigating… (up to a minute)">
          {inv ? "Investigate again" : "Ask AI why"}
        </ActionButton>
      )}
    </div>
  );
}

/** Share of spend as text plus a thin bar (the text carries the value; the bar is only a visual aid). */
function ShareBar({ share }: { share: number | null }) {
  const value = Math.max(0, Math.min(share ?? 0, 1));
  return (
    <div className="flex items-center justify-end gap-2">
      <span>{pct(share, 0)}</span>
      <div className="h-1.5 w-14 rounded-full bg-accent-soft" aria-hidden="true">
        <div className="h-1.5 rounded-full bg-accent" style={{ width: `${Math.round(value * 100)}%` }} />
      </div>
    </div>
  );
}

/** Where the money went (Meta regions) next to where leads say they are (lead-form city). */
function LocationsCard({ perf, clientId }: { perf: Performance; clientId: string }) {
  const regions = perf.locations ?? [];
  const cities = perf.lead_cities ?? [];
  const isProtected = new Set((perf.protected_locations ?? []).map((p) => p.trim().toLowerCase()));
  return (
    <Card
      title="Locations"
      description={
        <>
          Regions are Meta&apos;s estimate of where people were when they saw the ads; cities are what leads typed in the form. A region is flagged
          only when it costs far more per lead than the rest of the same ad set, after enough spend, and the gap is too big to be luck.
          {perf.protected_locations?.length ? <> Never suggested for exclusion: {perf.protected_locations.join(", ")}.</> : null}
        </>
      }
      actions={
        <Link href={`/clients/${clientId}/policy`} className={btnSecondary}>
          Location rules
        </Link>
      }
    >
      {regions.length === 0 && cities.length === 0 ? (
        <EmptyState title="No location numbers in this window">They arrive with the next sync.</EmptyState>
      ) : (
        <div className="-mx-5 -my-4 grid divide-y divide-line lg:grid-cols-2 lg:divide-x lg:divide-y-0">
          <div className="overflow-x-auto">
            <h3 className="px-3 pt-3 text-sm font-medium">
              Where the money went <span className="font-normal text-muted">· Meta regions, all ad sets</span>
            </h3>
            {regions.length === 0 ? (
              <p className="px-3 py-4 text-sm text-muted">No region numbers yet.</p>
            ) : (
              <table className="w-full text-sm">
                <thead className="border-b border-line">
                  <tr>
                    <th className={th}>Region</th>
                    <th className={`${thNum} whitespace-nowrap`}>Share of spend</th>
                    <th className={thNum}>Spend</th>
                    <th className={thNum}>Leads</th>
                    <th className={thNum}>CPL</th>
                    <th className={th}>Check</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {regions.map((r) => (
                    <tr key={r.location}>
                      <td className={td}>
                        <div className="font-medium">{r.location}</div>
                        {isProtected.has(r.location.trim().toLowerCase()) && <div className="text-xs text-muted">Protected</div>}
                      </td>
                      <td className={tdNum}>
                        <ShareBar share={r.share_of_spend} />
                      </td>
                      <td className={tdNum}>{money(r.spend)}</td>
                      <td className={tdNum}>{num(r.leads)}</td>
                      <td className={tdNum}>{money(r.cpl)}</td>
                      <td className={`${td} min-w-40`}>
                        {r.flagged_in.length ? (
                          <Badge tone="warning">Much worse in {r.flagged_in.join(", ")}</Badge>
                        ) : (
                          <span className="text-muted">–</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
          <div className="overflow-x-auto">
            <h3 className="px-3 pt-3 text-sm font-medium">
              Where leads say they are <span className="font-normal text-muted">· lead-form city</span>
            </h3>
            {cities.length === 0 ? (
              <p className="px-3 py-4 text-sm text-muted">No leads in this window.</p>
            ) : (
              <table className="w-full text-sm">
                <thead className="border-b border-line">
                  <tr>
                    <th className={th}>City</th>
                    <th className={thNum}>Leads</th>
                    <th className={thNum}>Reviewed</th>
                    <th className={thNum}>Qualified</th>
                    <th className={thNum}>Junk</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {cities.map((c) => (
                    <tr key={c.city}>
                      <td className={`${td} font-medium`}>{c.city}</td>
                      <td className={tdNum}>{num(c.leads)}</td>
                      <td className={tdNum}>{num(c.reviewed)}</td>
                      <td className={tdNum}>{num(c.qualified)}</td>
                      <td className={tdNum}>
                        {num(c.junk)}
                        {c.junk_rate != null && <div className="text-xs text-muted">{pct(c.junk_rate, 0)} of reviewed</div>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}
    </Card>
  );
}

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

  const [me, client, perf, reports, investigations, aiStatus] = await Promise.all([
    getMe(),
    api<Client>(`/clients/${id}`),
    api<Performance>(`/clients/${id}/performance?days=${days}`),
    api<Report[]>(`/clients/${id}/reports?limit=1`),
    api<Investigation[]>(`/investigations?client_id=${id}&limit=100`),
    api<InvestigatorStatus>("/investigations/status"),
  ]);
  const canAct = APPROVER_ROLES.includes(me.role);
  const latestInv = new Map<string, Investigation>();
  for (const inv of investigations) if (!latestInv.has(inv.adset_id)) latestInv.set(inv.adset_id, inv);
  const canInvestigate = canAct && aiStatus.available;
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

        <Card
          title="Ad sets"
          description={
            <>
              What each agent sees. Findings use your rules; ad sets in Meta&apos;s learning phase are left alone. AI investigations:{" "}
              {aiStatus.available
                ? `${aiStatus.used_last_24h} of ${aiStatus.max_per_day} used in the last 24 hours.`
                : (aiStatus.reason ?? "unavailable.")}
            </>
          }
        >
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
                          <AiCell a={a} inv={latestInv.get(a.adset_id)} clientId={id} canInvestigate={canInvestigate && active} />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Card>

        <LocationsCard perf={perf} clientId={id} />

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
