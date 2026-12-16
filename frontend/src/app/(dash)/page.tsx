import Link from "next/link";
import { Suspense } from "react";
import { Badge, EmptyState, PageHeader, Skeleton, StatTile, td, tdNum, th, thNum, type Tone } from "@/components/ui";
import { api } from "@/lib/api";
import { money, moneyCompact, num, pct, shortDate } from "@/lib/format";
import type { CplStatus, Dashboard } from "@/lib/types";

export const metadata = { title: "Overview" };

const CPL_STATUS: Record<Exclude<CplStatus, null>, { tone: Tone; label: string }> = {
  good: { tone: "good", label: "On target" },
  warning: { tone: "warning", label: "Above target" },
  bad: { tone: "critical", label: "Over max" },
};

export default function OverviewPage() {
  return (
    <>
      <PageHeader title="Overview" description="All clients, last 7 complete days. Numbers are calculated by code from Meta and your lead reviews." />
      <Suspense fallback={<Skeleton rows={5} />}>
        <Overview />
      </Suspense>
    </>
  );
}

async function Overview() {
  const data = await api<Dashboard>("/dashboard");
  const rows = data.clients;
  if (rows.length === 0) {
    return (
      <EmptyState title="No clients yet">
        Add your brands as clients and link their Meta ad accounts in{" "}
        <Link href="/settings" className="text-accent underline">
          Settings
        </Link>
        .
      </EmptyState>
    );
  }

  const t = rows.reduce(
    (a, r) => ({
      spend: a.spend + r.last_7_days.spend,
      leads: a.leads + r.last_7_days.leads,
      reviewed: a.reviewed + r.last_7_days.reviewed,
      qualified: a.qualified + r.last_7_days.qualified,
      approvals: a.approvals + r.pending_approvals,
      toReview: a.toReview + r.leads_to_review,
    }),
    { spend: 0, leads: 0, reviewed: 0, qualified: 0, approvals: 0, toReview: 0 },
  );
  const cpl = t.leads ? t.spend / t.leads : null;
  const qualifiedCpl = cpl && t.qualified && t.reviewed ? cpl / (t.qualified / t.reviewed) : null;

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <StatTile label="Spend" value={moneyCompact(t.spend)} hint={`${shortDate(data.window.start)} – ${shortDate(data.window.end)}`} />
        <StatTile label="Leads (Meta)" value={num(t.leads)} />
        <StatTile label="Cost per lead" value={money(cpl)} />
        <StatTile label="Cost per qualified lead" value={money(qualifiedCpl)} hint={t.reviewed ? `from ${num(t.reviewed)} reviewed leads` : "no leads reviewed yet"} />
        <StatTile label="Approvals waiting" value={num(t.approvals)} hint={<Link href="/approvals" className="text-accent hover:underline">Review suggestions</Link>} />
        <StatTile label="Leads to review" value={num(t.toReview)} hint={<Link href="/leads?status=new" className="text-accent hover:underline">Mark leads</Link>} />
      </div>

      <div className="overflow-x-auto rounded-lg border border-line bg-surface">
        <table className="w-full text-sm">
          <thead className="border-b border-line">
            <tr>
              <th className={th}>Client</th>
              <th className={thNum}>Spend</th>
              <th className={thNum}>Leads</th>
              <th className={thNum}>CPL</th>
              <th className={th}>vs target</th>
              <th className={thNum}>Qualified CPL</th>
              <th className={thNum}>Qualified rate</th>
              <th className={thNum}>Approvals</th>
              <th className={thNum}>To review</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {rows.map((r) => {
              const s = r.last_7_days;
              const status = r.cpl_status ? CPL_STATUS[r.cpl_status] : null;
              return (
                <tr key={r.client_id} className="hover:bg-canvas/60">
                  <td className={td}>
                    <Link href={`/clients/${r.client_id}`} className="font-medium text-accent hover:underline">
                      {r.name}
                    </Link>
                  </td>
                  <td className={tdNum}>{money(s.spend)}</td>
                  <td className={tdNum}>{num(s.leads)}</td>
                  <td className={tdNum}>{money(s.cpl)}</td>
                  <td className={td}>
                    {status ? <Badge tone={status.tone}>{status.label}</Badge> : <span className="text-muted">No leads yet</span>}
                    <div className="mt-0.5 text-xs text-muted">target {money(r.target_cpl)}</div>
                  </td>
                  <td className={tdNum}>{money(s.qualified_cpl)}</td>
                  <td className={tdNum}>
                    {s.reviewed ? pct(s.qualified / s.reviewed, 0) : "–"}
                    <div className="text-xs text-muted">{num(s.reviewed)} reviewed</div>
                  </td>
                  <td className={tdNum}>
                    {r.pending_approvals ? (
                      <Link href={`/approvals?client=${r.client_id}`} className="font-medium text-accent hover:underline">
                        {r.pending_approvals}
                      </Link>
                    ) : (
                      <span className="text-muted">0</span>
                    )}
                  </td>
                  <td className={tdNum}>
                    {r.leads_to_review ? (
                      <Link href={`/leads?client=${r.client_id}&status=new`} className="font-medium text-accent hover:underline">
                        {r.leads_to_review}
                      </Link>
                    ) : (
                      <span className="text-muted">0</span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
