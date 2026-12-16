import Link from "next/link";
import { Suspense } from "react";
import { ConfidenceBadge } from "@/components/investigation-ui";
import { Badge, Card, EmptyState, PageHeader, Skeleton, td, tdNum, th, thNum } from "@/components/ui";
import { api } from "@/lib/api";
import { dateTime, num } from "@/lib/format";
import type { Investigation, InvestigatorStatus } from "@/lib/types";

export const metadata = { title: "AI investigations" };

export default function InvestigationsPage() {
  return (
    <>
      <PageHeader
        title="AI investigations"
        description="When the rules flag a problem, the Investigator agent decides which data to check, works out the most likely cause and suggests the least drastic fix. It can only read data: any change it suggests still needs your approval and the Safety Gateway's checks."
      />
      <Suspense fallback={<Skeleton rows={6} />}>
        <Investigations />
      </Suspense>
    </>
  );
}

async function Investigations() {
  const [rows, status] = await Promise.all([
    api<Investigation[]>("/investigations?limit=100"),
    api<InvestigatorStatus>("/investigations/status"),
  ]);
  return (
    <div className="space-y-6">
      <p className="text-sm text-muted">
        {status.available ? (
          <>
            {status.used_last_24h} of {status.max_per_day} investigations used in the last 24 hours.{" "}
            {status.auto
              ? `New problems are investigated automatically after the 3-hourly check (each ad set at most once every ${status.cooldown_hours} hours).`
              : "Automatic investigations are off; start one from a client page."}
          </>
        ) : (
          <>Investigations are unavailable: {status.reason}</>
        )}
      </p>
      <Card>
        {rows.length === 0 ? (
          <EmptyState title="No investigations yet">
            Open a client and click &ldquo;Ask AI why&rdquo; on an ad set with a problem, or wait for the next automatic check.
          </EmptyState>
        ) : (
          <div className="-mx-5 -my-4 overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="border-b border-line">
                <tr>
                  <th className={th}>When</th>
                  <th className={th}>Ad set</th>
                  <th className={th}>Diagnosis</th>
                  <th className={th}>Suggested fix</th>
                  <th className={th}>What happened</th>
                  <th className={thNum}>AI calls</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {rows.map((i) => (
                  <tr key={i.id}>
                    <td className={`${td} whitespace-nowrap`}>
                      <Link href={`/investigations/${i.id}`} className="text-accent hover:underline">
                        {dateTime(i.started_at)}
                      </Link>
                      <div className="text-xs text-muted">{i.trigger === "auto" ? "Automatic" : "Asked by a person"}</div>
                    </td>
                    <td className={td}>
                      <div className="font-medium">{i.adset}</div>
                      <div className="text-xs text-muted">{i.client}</div>
                    </td>
                    <td className={td}>
                      {i.status === "completed" ? (
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span>{i.root_cause_label}</span>
                          <ConfidenceBadge confidence={i.confidence} />
                        </div>
                      ) : i.status === "failed" ? (
                        <Badge tone="critical">Failed</Badge>
                      ) : (
                        <span className="text-muted">Running…</span>
                      )}
                    </td>
                    <td className={td}>{i.action_label ?? "–"}</td>
                    <td className={`${td} max-w-80 text-muted`}>{i.status === "failed" ? i.error : (i.outcome ?? "–")}</td>
                    <td className={tdNum}>{num(i.llm_calls)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
