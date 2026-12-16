import Link from "next/link";
import { Suspense } from "react";
import { Badge, Card, EmptyState, PageHeader, Skeleton, td, th, type Tone } from "@/components/ui";
import { api, APPROVER_ROLES, getMe } from "@/lib/api";
import { dateTime } from "@/lib/format";
import type { Recommendation, RecStatus } from "@/lib/types";
import { AdviceItem, ApprovalCard } from "./approval-card";

export const metadata = { title: "Approvals" };

const DECIDED: Record<string, { tone: Tone; label: string }> = {
  executed: { tone: "good", label: "Applied" },
  rejected: { tone: "neutral", label: "Rejected" },
  blocked: { tone: "critical", label: "Blocked" },
  failed: { tone: "critical", label: "Failed" },
  expired: { tone: "neutral", label: "Expired" },
};

export default function ApprovalsPage({ searchParams }: { searchParams: Promise<{ client?: string }> }) {
  return (
    <>
      <PageHeader
        title="Approvals"
        description="The agents suggest; nothing changes on Meta until someone here approves. On Approve, the Safety Gateway re-checks every rule against the live ad set before acting, then confirms the change."
      />
      <Suspense fallback={<Skeleton rows={3} />}>
        <Approvals searchParams={searchParams} />
      </Suspense>
    </>
  );
}

async function Approvals({ searchParams }: { searchParams: Promise<{ client?: string }> }) {
  const { client } = await searchParams;
  const q = client ? `&client_id=${encodeURIComponent(client)}` : "";
  const [me, pending, advice, decided] = await Promise.all([
    getMe(),
    api<Recommendation[]>(`/recommendations?status=pending${q}`),
    api<Recommendation[]>(`/recommendations?status=info&limit=20${q}`),
    api<Recommendation[]>(`/recommendations?status=executed,rejected,blocked,failed,expired&limit=25${q}`),
  ]);
  const canApprove = APPROVER_ROLES.includes(me.role);
  const sorted = [...pending].sort((a, b) => b.priority - a.priority);

  return (
    <div className="space-y-8">
      {client && (
        <p className="text-sm text-muted">
          Showing one client.{" "}
          <Link href="/approvals" className="text-accent underline">
            Show all clients
          </Link>
        </p>
      )}

      <section aria-labelledby="pending-h">
        <h2 id="pending-h" className="mb-3 text-base font-semibold">
          Waiting for approval <span className="font-normal text-muted">({sorted.length})</span>
        </h2>
        {!canApprove && sorted.length > 0 && (
          <p className="mb-3 text-sm text-muted">Your role can view suggestions but not approve them.</p>
        )}
        {sorted.length === 0 ? (
          <EmptyState title="Nothing to approve">New suggestions appear here after the agents run (every 3 hours, or from a client page).</EmptyState>
        ) : (
          <div className="space-y-3">
            {sorted.map((r) => (
              <ApprovalCard key={r.id} rec={r} canApprove={canApprove} />
            ))}
          </div>
        )}
      </section>

      {advice.length > 0 && (
        <Card title="Advice" description="Things worth a look that the system cannot change for you (creatives, lead forms, campaign-level budgets).">
          <ul className="divide-y divide-line">
            {advice.map((r) => (
              <AdviceItem key={r.id} rec={r} />
            ))}
          </ul>
        </Card>
      )}

      <Card title="Recent decisions">
        {decided.length === 0 ? (
          <p className="text-sm text-muted">No decisions yet.</p>
        ) : (
          <div className="-mx-5 -my-4 overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="border-b border-line">
                <tr>
                  <th className={th}>When</th>
                  <th className={th}>Client</th>
                  <th className={th}>Suggestion</th>
                  <th className={th}>Outcome</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {decided.map((r) => {
                  const d = DECIDED[r.status as Exclude<RecStatus, "pending" | "info">] ?? { tone: "neutral" as Tone, label: r.status };
                  const failed = (r.policy_result?.checks ?? []).filter((c) => !c.passed);
                  return (
                    <tr key={r.id}>
                      <td className={`${td} whitespace-nowrap text-muted`}>{dateTime(r.decided_at ?? r.created_at)}</td>
                      <td className={td}>{r.client}</td>
                      <td className={td}>{r.title}</td>
                      <td className={td}>
                        <Badge tone={d.tone}>{d.label}</Badge>
                        {failed.map((c) => (
                          <div key={c.name} className="mt-1 text-xs text-critical-text">
                            {c.detail}
                          </div>
                        ))}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
