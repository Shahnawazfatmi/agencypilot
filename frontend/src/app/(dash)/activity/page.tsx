import { Suspense } from "react";
import { Badge, Card, PageHeader, Skeleton, td, th, type Tone } from "@/components/ui";
import { ADMIN_ROLES, api, getMe } from "@/lib/api";
import { dateTime, humanize, money } from "@/lib/format";
import type { AgentRun, AuditEntry, Client, Execution } from "@/lib/types";

export const metadata = { title: "Activity" };

const EXEC_TONE: Record<string, { tone: Tone; label: string }> = {
  succeeded: { tone: "good", label: "Applied & verified" },
  unverified: { tone: "warning", label: "Not confirmed yet" },
  failed: { tone: "critical", label: "Failed" },
};

const RUN_TONE: Record<string, Tone> = { completed: "good", running: "info", failed: "critical", skipped: "neutral" };

function describeChange(e: Execution): string {
  const before = e.before ?? {};
  const after = e.after ?? {};
  if (e.action_type === "update_budget") {
    const b = typeof before.daily_budget === "number" ? money(before.daily_budget / 100) : "?";
    const a = typeof after.daily_budget === "number" ? money(after.daily_budget / 100) : "?";
    return `Daily budget ${b} → ${a}`;
  }
  return `Status ${String(before.status ?? "?")} → ${String(after.status ?? "?")}`;
}

function runSummary(r: AgentRun): string {
  const s = r.summary ?? {};
  if (r.error) return r.error;
  if (typeof s.skipped === "string") return `Skipped: ${s.skipped}`;
  const parts: string[] = [];
  if (Array.isArray(s.recommendations_created)) parts.push(`${s.recommendations_created.length} suggestion(s)`);
  if (typeof s.adsets_evaluated === "number") parts.push(`${s.adsets_evaluated} ad sets checked`);
  if (typeof s.generated_by === "string") parts.push(s.generated_by === "llm" ? "written by AI" : "template");
  if (r.agent === "investigator" && typeof s.adset === "string") {
    parts.push(`${s.adset}: ${humanize(String(s.root_cause ?? s.status ?? ""))}`);
    if (typeof s.llm_calls === "number") parts.push(`${s.llm_calls} AI call(s)`);
  }
  for (const k of ["campaigns", "adsets", "insight_rows", "leads_new"]) if (typeof s[k] === "number") parts.push(`${s[k]} ${humanize(k).toLowerCase()}`);
  return parts.join(" · ") || "–";
}

export default function ActivityPage() {
  return (
    <>
      <PageHeader title="Activity" description="Everything the system did and who approved it. Kept for audit." />
      <Suspense fallback={<Skeleton rows={8} />}>
        <Activity />
      </Suspense>
    </>
  );
}

async function Activity() {
  const me = await getMe();
  const isAdmin = ADMIN_ROLES.includes(me.role);
  const [clients, executions, runs, audit] = await Promise.all([
    api<Client[]>("/clients"),
    api<Execution[]>("/executions?limit=50"),
    api<AgentRun[]>("/agents/runs?limit=50"),
    isAdmin ? api<AuditEntry[]>("/audit?limit=100") : Promise.resolve(null),
  ]);
  const clientName = new Map(clients.map((c) => [c.id, c.name]));

  return (
    <div className="space-y-6">
      <Card title="Changes made on Meta" description="Each one was approved by a person and passed every Safety Gateway check.">
        {executions.length === 0 ? (
          <p className="text-sm text-muted">No changes yet.</p>
        ) : (
          <div className="-mx-5 -my-4 overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="border-b border-line">
                <tr>
                  <th className={th}>When</th>
                  <th className={th}>Client</th>
                  <th className={th}>Change</th>
                  <th className={th}>Result</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {executions.map((e) => {
                  const s = EXEC_TONE[e.status] ?? { tone: "neutral" as Tone, label: e.status };
                  return (
                    <tr key={e.id}>
                      <td className={`${td} whitespace-nowrap text-muted`}>{dateTime(e.executed_at)}</td>
                      <td className={td}>{clientName.get(e.client_id) ?? "–"}</td>
                      <td className={td}>
                        <div className="font-medium">{humanize(e.action_type)}</div>
                        <div className="text-xs text-muted">{describeChange(e)}</div>
                      </td>
                      <td className={td}>
                        <Badge tone={s.tone}>{s.label}</Badge>
                        {e.reconciled && <div className="mt-1 text-xs text-muted">Checked against Meta after a timeout</div>}
                        {e.error && <div className="mt-1 text-xs text-critical-text">{e.error}</div>}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card title="Agent runs" description="Sync, analysis and report runs, scheduled or started by hand.">
        {runs.length === 0 ? (
          <p className="text-sm text-muted">No runs yet.</p>
        ) : (
          <div className="-mx-5 -my-4 overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="border-b border-line">
                <tr>
                  <th className={th}>Started</th>
                  <th className={th}>Agent</th>
                  <th className={th}>Client</th>
                  <th className={th}>Trigger</th>
                  <th className={th}>Status</th>
                  <th className={th}>Summary</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {runs.map((r) => (
                  <tr key={r.id}>
                    <td className={`${td} whitespace-nowrap text-muted`}>{dateTime(r.started_at)}</td>
                    <td className={td}>{humanize(r.agent)}</td>
                    <td className={td}>{r.client_id ? (clientName.get(r.client_id) ?? "–") : "All"}</td>
                    <td className={td}>{humanize(r.trigger)}</td>
                    <td className={td}>
                      <Badge tone={RUN_TONE[r.status] ?? "neutral"}>{humanize(r.status)}</Badge>
                    </td>
                    <td className={`${td} text-muted`}>{runSummary(r)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {audit && (
        <Card title="Audit log" description="Security-relevant events: who viewed lead contact details, rule changes, Meta connections, approvals.">
          <div className="-mx-5 -my-4 overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="border-b border-line">
                <tr>
                  <th className={th}>When</th>
                  <th className={th}>Event</th>
                  <th className={th}>By</th>
                  <th className={th}>Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {audit.map((a) => (
                  <tr key={a.id}>
                    <td className={`${td} whitespace-nowrap text-muted`}>{dateTime(a.created_at)}</td>
                    <td className={td}>{humanize(a.event_type.replace(/\./g, " "))}</td>
                    <td className={td}>{humanize(a.actor_type)}</td>
                    <td className={`${td} max-w-md truncate text-xs text-muted`} title={a.details ? JSON.stringify(a.details) : ""}>
                      {a.details ? JSON.stringify(a.details) : "–"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  );
}
