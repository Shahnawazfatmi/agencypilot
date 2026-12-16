"use client";

import { useState, useTransition } from "react";
import { revealLead, setLeadStatus } from "@/app/actions";
import { ActionMessage } from "@/components/client-ui";
import { Badge, td } from "@/components/ui";
import { dateTime, humanize } from "@/lib/format";
import type { ActionState, Lead, LeadStatus } from "@/lib/types";

const STATUSES: { value: LeadStatus; label: string }[] = [
  { value: "new", label: "New" },
  { value: "contacted", label: "Contacted" },
  { value: "qualified", label: "Qualified" },
  { value: "converted", label: "Converted" },
  { value: "junk", label: "Junk" },
  { value: "lost", label: "Lost" },
];

export function LeadRow({ lead, canEdit }: { lead: Lead; canEdit: boolean }) {
  const [status, setStatus] = useState<LeadStatus>(lead.status);
  const [saveState, setSaveState] = useState<ActionState>(null);
  const [revealed, setRevealed] = useState<Lead | null>(null);
  const [revealError, setRevealError] = useState<string | null>(null);
  const [pending, start] = useTransition();
  const shown = revealed ?? lead;

  return (
    <tr className="align-top">
      <td className={`${td} whitespace-nowrap text-muted`}>{dateTime(lead.created_time)}</td>
      <td className={td}>
        <div className="font-medium">{shown.name ?? "–"}</div>
        <div className="text-xs text-muted">
          {shown.phone ?? "–"}
          {shown.email && <> · {shown.email}</>}
        </div>
        {revealed?.answers && Object.keys(revealed.answers).length > 0 && (
          <dl className="mt-1 space-y-0.5 text-xs">
            {Object.entries(revealed.answers).map(([q, a]) => (
              <div key={q}>
                <dt className="inline text-muted">{humanize(q)}: </dt>
                <dd className="inline">{a}</dd>
              </div>
            ))}
          </dl>
        )}
        {canEdit && !revealed && (
          <button
            type="button"
            className="mt-1 text-xs font-medium text-accent hover:underline disabled:opacity-50"
            disabled={pending}
            onClick={() =>
              start(async () => {
                const res = await revealLead(lead.id);
                if (res.ok && res.lead) setRevealed(res.lead);
                else setRevealError(res.message);
              })
            }
          >
            Show contact
          </button>
        )}
        {revealError && <p className="mt-1 text-xs text-critical-text">{revealError}</p>}
      </td>
      <td className={td}>{lead.city ?? "–"}</td>
      <td className={td}>{lead.adset ?? "–"}</td>
      <td className={td}>
        {lead.quality_flags.length === 0 ? (
          <span className="text-muted">OK</span>
        ) : (
          <ul className="space-y-1">
            {lead.quality_flags.map((f) => (
              <li key={f}>
                <Badge tone={lead.is_junk_suspected ? "warning" : "info"}>{humanize(f)}</Badge>
              </li>
            ))}
          </ul>
        )}
      </td>
      <td className={`${td} w-44`}>
        {canEdit ? (
          <>
            <label className="sr-only" htmlFor={`status-${lead.id}`}>
              Lead status
            </label>
            <select
              id={`status-${lead.id}`}
              value={status}
              disabled={pending}
              onChange={(e) => {
                const next = e.target.value as LeadStatus;
                const prev = status;
                setStatus(next);
                start(async () => {
                  const res = await setLeadStatus(lead.id, next);
                  setSaveState(res);
                  if (!res?.ok) setStatus(prev);
                });
              }}
              className="w-full rounded-md border border-baseline bg-surface px-2 py-1 text-sm"
            >
              {STATUSES.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
            </select>
            <div className="mt-1">
              <ActionMessage state={saveState} />
            </div>
          </>
        ) : (
          humanize(lead.status)
        )}
      </td>
    </tr>
  );
}
