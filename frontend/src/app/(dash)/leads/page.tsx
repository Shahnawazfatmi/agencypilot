import Link from "next/link";
import { Suspense } from "react";
import { EmptyState, PageHeader, Skeleton, th } from "@/components/ui";
import { api, getMe, PII_ROLES } from "@/lib/api";
import type { Client, Lead } from "@/lib/types";
import { LeadRow } from "./lead-row";

export const metadata = { title: "Leads" };

type Search = Promise<{ client?: string; status?: string }>;

const STATUS_FILTERS = [
  { value: "new", label: "To review" },
  { value: "", label: "All" },
  { value: "contacted", label: "Contacted" },
  { value: "qualified", label: "Qualified" },
  { value: "converted", label: "Converted" },
  { value: "junk", label: "Junk" },
  { value: "lost", label: "Lost" },
];

export default function LeadsPage({ searchParams }: { searchParams: Search }) {
  return (
    <>
      <PageHeader
        title="Leads"
        description="Mark each lead after contacting it. These marks teach the agents which ad sets bring real customers, so cost per qualified lead becomes reliable."
      />
      <Suspense fallback={<Skeleton rows={8} />}>
        <Leads searchParams={searchParams} />
      </Suspense>
    </>
  );
}

async function Leads({ searchParams }: { searchParams: Search }) {
  const sp = await searchParams;
  const [me, clients] = await Promise.all([getMe(), api<Client[]>("/clients")]);
  const active = clients.filter((c) => c.status === "active");
  if (active.length === 0) return <EmptyState title="No clients yet">Add clients in Settings.</EmptyState>;

  const clientId = active.some((c) => c.id === sp.client) ? sp.client! : active[0].id;
  const status = sp.status ?? "new";
  const leads = await api<Lead[]>(`/clients/${clientId}/leads?limit=200${status ? `&status=${encodeURIComponent(status)}` : ""}`);
  const canEdit = PII_ROLES.includes(me.role);
  const href = (c: string, s: string) => `/leads?client=${c}&status=${s}`;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-1" role="group" aria-label="Client">
        {active.map((c) => (
          <Link
            key={c.id}
            href={href(c.id, status)}
            aria-current={c.id === clientId ? "page" : undefined}
            className={`rounded-md border px-3 py-1.5 text-sm ${c.id === clientId ? "border-accent bg-accent-soft font-medium text-accent" : "border-line bg-surface text-muted hover:text-ink"}`}
          >
            {c.name}
          </Link>
        ))}
      </div>
      <div className="flex flex-wrap gap-1 border-b border-line" role="group" aria-label="Status">
        {STATUS_FILTERS.map((f) => (
          <Link
            key={f.value || "all"}
            href={href(clientId, f.value)}
            aria-current={f.value === status ? "page" : undefined}
            className={`-mb-px border-b-2 px-3 py-2 text-sm ${f.value === status ? "border-accent font-medium text-accent" : "border-transparent text-muted hover:text-ink"}`}
          >
            {f.label}
          </Link>
        ))}
      </div>

      {!canEdit && <p className="text-sm text-muted">Your role can see lead counts but not contact details or statuses.</p>}

      {leads.length === 0 ? (
        <EmptyState title={status === "new" ? "All caught up" : "No leads here"}>
          {status === "new" ? "Every lead for this client has been reviewed." : "Try another filter."}
        </EmptyState>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-line bg-surface">
          <table className="w-full text-sm">
            <thead className="border-b border-line">
              <tr>
                <th className={th}>Received</th>
                <th className={th}>Lead</th>
                <th className={th}>City</th>
                <th className={th}>Ad set</th>
                <th className={th}>Checks</th>
                <th className={th}>Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {leads.map((l) => (
                <LeadRow key={l.id} lead={l} canEdit={canEdit} />
              ))}
            </tbody>
          </table>
          {leads.length === 200 && <p className="px-3 py-2 text-xs text-muted">Showing the newest 200.</p>}
        </div>
      )}
    </div>
  );
}
