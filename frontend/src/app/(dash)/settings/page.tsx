import Link from "next/link";
import { Suspense } from "react";
import { discoverAccounts, revokeConnection, syncNow } from "@/app/actions";
import { ActionButton } from "@/components/client-ui";
import { Badge, Card, PageHeader, Skeleton, td, th } from "@/components/ui";
import { ADMIN_ROLES, APPROVER_ROLES, api, getMe } from "@/lib/api";
import { dateTime } from "@/lib/format";
import type { AdAccount, Client, MetaConnection, TeamMember } from "@/lib/types";
import { AccountLink, AddClientForm, AddConnectionForm, AddUserForm, KillSwitch } from "./forms";

export const metadata = { title: "Settings" };

const ROLE_LABEL: Record<string, string> = { owner: "Owner", admin: "Admin", media_buyer: "Media buyer", analyst: "Analyst", sales: "Sales" };

export default function SettingsPage() {
  return (
    <>
      <PageHeader title="Settings" description="Emergency stop, Meta connection, which ad account belongs to which client, and your team." />
      <Suspense fallback={<Skeleton rows={8} />}>
        <Settings />
      </Suspense>
    </>
  );
}

async function Settings() {
  const me = await getMe();
  const isAdmin = ADMIN_ROLES.includes(me.role);
  const [connections, accounts, clients, team] = await Promise.all([
    api<MetaConnection[]>("/meta/connections"),
    api<AdAccount[]>("/meta/ad-accounts"),
    api<Client[]>("/clients"),
    api<TeamMember[]>("/auth/users"),
  ]);
  const activeClients = clients.filter((c) => c.status === "active");

  return (
    <div className="space-y-6">
      <Card
        title="Emergency stop"
        description="Blocks every change on Meta for all clients at once. Monitoring, leads and reports keep working."
      >
        <KillSwitch enabled={me.agency.kill_switch} canEdit={isAdmin} />
      </Card>

      <Card
        title="Meta connection"
        description={
          <>
            Use a Business Manager system-user token. It is encrypted on the server and never shown again. Setup steps:
            docs/META_SETUP_CHECKLIST.md.
          </>
        }
      >
        {connections.length > 0 && (
          <ul className="mb-4 divide-y divide-line">
            {connections.map((c) => (
              <li key={c.id} className="flex flex-wrap items-start justify-between gap-3 py-3 first:pt-0">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="font-medium">{c.label}</span>
                    <Badge tone={c.status === "active" ? "good" : c.status === "invalid" ? "critical" : "neutral"}>
                      {c.status === "active" ? "Active" : c.status === "invalid" ? "Token invalid" : "Revoked"}
                    </Badge>
                  </div>
                  <p className="text-sm text-muted">
                    Meta user {c.meta_user_name ?? c.meta_user_id} · checked {dateTime(c.last_checked_at)}
                  </p>
                  {c.status === "active" && c.missing_permissions.length > 0 && (
                    <p className="mt-1 text-sm text-warning-text">Missing permissions: {c.missing_permissions.join(", ")}</p>
                  )}
                </div>
                {isAdmin && c.status !== "revoked" && (
                  <div className="flex gap-2">
                    <ActionButton action={discoverAccounts.bind(null, c.id)} pendingText="Looking…">
                      Find ad accounts
                    </ActionButton>
                    <ActionButton
                      action={revokeConnection.bind(null, c.id)}
                      variant="danger"
                      confirm="Revoke this connection? Its token is destroyed and syncing stops until you add a new one."
                    >
                      Revoke
                    </ActionButton>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
        {isAdmin ? <AddConnectionForm /> : connections.length === 0 && <p className="text-sm text-muted">No connection yet. Ask an admin.</p>}
      </Card>

      <Card
        title="Ad accounts"
        description="Link each ad account to the client it belongs to. Only linked accounts are synced and analysed."
        actions={
          APPROVER_ROLES.includes(me.role) &&
          accounts.some((a) => a.client_id) && (
            <ActionButton action={syncNow.bind(null, undefined)} pendingText="Syncing…">
              Sync all now
            </ActionButton>
          )
        }
      >
        {accounts.length === 0 ? (
          <p className="text-sm text-muted">No ad accounts found yet. Add a Meta connection above.</p>
        ) : (
          <div className="-mx-5 -my-4 overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="border-b border-line">
                <tr>
                  <th className={th}>Ad account</th>
                  <th className={th}>Currency · timezone</th>
                  <th className={th}>Last sync</th>
                  <th className={th}>Client</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {accounts.map((a) => (
                  <tr key={a.id}>
                    <td className={td}>
                      <div className="font-medium">{a.name ?? a.meta_account_id}</div>
                      <div className="text-xs text-muted">{a.meta_account_id}</div>
                    </td>
                    <td className={`${td} text-muted`}>
                      {a.currency ?? "–"} · {a.timezone ?? "–"}
                    </td>
                    <td className={`${td} text-muted`}>{dateTime(a.last_synced_at)}</td>
                    <td className={`${td} w-64`}>
                      <AccountLink accountId={a.id} clientId={a.client_id} clients={activeClients.map((c) => ({ id: c.id, name: c.name }))} canEdit={isAdmin} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card title="Clients" description="Each brand or business you run ads for. New clients start with default rules: set their targets before trusting suggestions.">
        <ul className="mb-4 divide-y divide-line">
          {clients.map((c) => (
            <li key={c.id} className="flex items-center justify-between py-2 first:pt-0">
              <div>
                <Link href={`/clients/${c.id}`} className="font-medium text-accent hover:underline">
                  {c.name}
                </Link>
                <span className="text-sm text-muted">
                  {" "}
                  · {c.industry ?? "No industry"} · {c.ad_accounts?.length ?? 0} ad account(s)
                  {c.status === "archived" && " · archived"}
                </span>
              </div>
              <Link href={`/clients/${c.id}/policy`} className="text-sm text-accent hover:underline">
                Rules
              </Link>
            </li>
          ))}
          {clients.length === 0 && <li className="py-2 text-sm text-muted">No clients yet.</li>}
        </ul>
        {isAdmin && <AddClientForm />}
      </Card>

      <Card title="Team" description="Owners and admins manage settings; media buyers approve changes; sales mark leads; analysts can only view.">
        <ul className="mb-4 divide-y divide-line">
          {team.map((u) => (
            <li key={u.user_id} className="flex items-center justify-between py-2 first:pt-0">
              <div>
                <span className="font-medium">{u.full_name ?? u.email}</span>
                <span className="text-sm text-muted"> · {u.email}</span>
              </div>
              <span className="text-sm text-muted">
                {ROLE_LABEL[u.role] ?? u.role}
                {!u.is_active && " · inactive"}
              </span>
            </li>
          ))}
        </ul>
        {isAdmin && <AddUserForm />}
      </Card>
    </div>
  );
}
