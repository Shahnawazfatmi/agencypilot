"use client";

import { useActionState, useState, useTransition } from "react";
import { addConnection, addUser, createClient, linkAccount, setKillSwitch } from "@/app/actions";
import { ActionMessage, SubmitButton } from "@/components/client-ui";
import { btnDanger, btnPrimary, input, label } from "@/components/ui";
import type { ActionState } from "@/lib/types";

export function KillSwitch({ enabled, canEdit }: { enabled: boolean; canEdit: boolean }) {
  const [reason, setReason] = useState("");
  const [state, setState] = useState<ActionState>(null);
  const [pending, start] = useTransition();
  const toggle = () => {
    const turningOn = !enabled;
    if (!window.confirm(turningOn ? "Turn ON the emergency stop? Every change on Meta will be blocked." : "Turn the emergency stop off?")) return;
    start(async () => setState(await setKillSwitch(turningOn, reason)));
  };
  return (
    <div className="space-y-3">
      <p className="text-sm">
        Status: <strong className={enabled ? "text-critical-text" : "text-good-text"}>{enabled ? "ON - all changes blocked" : "Off"}</strong>
      </p>
      {canEdit && (
        <div className="flex flex-wrap items-end gap-2">
          <div className="min-w-64 flex-1">
            <label htmlFor="ks-reason" className={label}>
              Reason <span className="font-normal text-muted">(recorded in the audit log)</span>
            </label>
            <input id="ks-reason" className={input} value={reason} onChange={(e) => setReason(e.target.value)} maxLength={300} />
          </div>
          <button type="button" className={enabled ? btnPrimary : btnDanger} disabled={pending} onClick={toggle}>
            {pending ? "Saving…" : enabled ? "Turn off" : "Turn ON emergency stop"}
          </button>
        </div>
      )}
      <ActionMessage state={state} />
    </div>
  );
}

export function AddConnectionForm() {
  const [state, action] = useActionState(addConnection, null);
  return (
    <form action={action} className="grid gap-3 border-t border-line pt-4 md:grid-cols-[1fr_2fr_auto] md:items-end">
      <div>
        <label htmlFor="conn-label" className={label}>
          Name
        </label>
        <input id="conn-label" name="label" required placeholder="Agency system user" defaultValue={state?.values?.label} className={input} />
      </div>
      <div>
        <label htmlFor="conn-token" className={label}>
          System-user access token
        </label>
        <input id="conn-token" name="access_token" type="password" required minLength={10} autoComplete="off" className={input} />
      </div>
      <SubmitButton pendingText="Checking with Meta…">Connect</SubmitButton>
      <div className="md:col-span-3">
        <ActionMessage state={state} />
      </div>
    </form>
  );
}

export function AccountLink({
  accountId,
  clientId,
  clients,
  canEdit,
}: {
  accountId: string;
  clientId: string | null;
  clients: { id: string; name: string }[];
  canEdit: boolean;
}) {
  const [value, setValue] = useState(clientId ?? "");
  const [state, setState] = useState<ActionState>(null);
  const [pending, start] = useTransition();
  if (!canEdit) return <span>{clients.find((c) => c.id === clientId)?.name ?? "Not linked"}</span>;
  return (
    <div>
      <label className="sr-only" htmlFor={`acct-${accountId}`}>
        Client for this ad account
      </label>
      <select
        id={`acct-${accountId}`}
        value={value}
        disabled={pending}
        onChange={(e) => {
          const next = e.target.value;
          const prev = value;
          setValue(next);
          start(async () => {
            const res = await linkAccount(accountId, next);
            setState(res);
            if (!res?.ok) setValue(prev);
          });
        }}
        className="w-full rounded-md border border-baseline bg-surface px-2 py-1 text-sm"
      >
        <option value="">Not linked</option>
        {clients.map((c) => (
          <option key={c.id} value={c.id}>
            {c.name}
          </option>
        ))}
      </select>
      <div className="mt-1">
        <ActionMessage state={state} />
      </div>
    </div>
  );
}

export function AddClientForm() {
  const [state, action] = useActionState(createClient, null);
  return (
    <form action={action} className="grid gap-3 border-t border-line pt-4 md:grid-cols-[2fr_1fr_auto] md:items-end">
      <div>
        <label htmlFor="client-name" className={label}>
          Client name
        </label>
        <input id="client-name" name="name" required maxLength={200} defaultValue={state?.values?.name} className={input} />
      </div>
      <div>
        <label htmlFor="client-industry" className={label}>
          Industry
        </label>
        <input id="client-industry" name="industry" placeholder="Real estate" defaultValue={state?.values?.industry} className={input} />
      </div>
      <SubmitButton>Add client</SubmitButton>
      <div className="md:col-span-3">
        <ActionMessage state={state} />
      </div>
    </form>
  );
}

export function AddUserForm() {
  const [state, action] = useActionState(addUser, null);
  return (
    <form action={action} className="grid gap-3 border-t border-line pt-4 md:grid-cols-2 lg:grid-cols-[1.4fr_1fr_1fr_1.2fr_auto] lg:items-end">
      <div>
        <label htmlFor="user-email" className={label}>
          Email
        </label>
        <input id="user-email" name="email" type="email" required defaultValue={state?.values?.email} className={input} />
      </div>
      <div>
        <label htmlFor="user-name" className={label}>
          Name
        </label>
        <input id="user-name" name="full_name" defaultValue={state?.values?.full_name} className={input} />
      </div>
      <div>
        <label htmlFor="user-role" className={label}>
          Role
        </label>
        <select id="user-role" name="role" required defaultValue={state?.values?.role ?? "sales"} className={input}>
          <option value="admin">Admin</option>
          <option value="media_buyer">Media buyer</option>
          <option value="sales">Sales</option>
          <option value="analyst">Analyst</option>
        </select>
      </div>
      <div>
        <label htmlFor="user-password" className={label}>
          Temporary password
        </label>
        <input id="user-password" name="password" type="password" required minLength={10} autoComplete="new-password" className={input} />
      </div>
      <SubmitButton>Add user</SubmitButton>
      <div className="md:col-span-2 lg:col-span-5">
        <ActionMessage state={state} />
      </div>
    </form>
  );
}
