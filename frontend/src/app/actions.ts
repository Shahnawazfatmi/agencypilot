"use server";

/**
 * Every change made from the dashboard goes through these Server Actions.
 * They forward to the FastAPI backend with the user's own token, so the backend's role and
 * tenant checks (and, for approvals, the Safety Gateway's 13 checks) always apply.
 * A Server Action can be called by a direct POST, so none of them trust the browser.
 */
import { refresh } from "next/cache";
import { redirect } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { POLICY_FIELDS } from "@/lib/policy-fields";
import { clearSession, setSession } from "@/lib/session";
import type { ActionState, GatewayResult, Investigation, Lead, Policy } from "@/lib/types";

async function attempt(fn: () => Promise<string>, echo?: Record<string, string>): Promise<ActionState> {
  try {
    const message = await fn();
    refresh();
    return { ok: true, message };
  } catch (e) {
    if (e instanceof ApiError) return { ok: false, message: e.message, values: echo };
    throw e; // redirects and real bugs must propagate
  }
}

const str = (fd: FormData, key: string) => String(fd.get(key) ?? "").trim();
/** Non-secret fields to give back to the form after a failed submit (never passwords or tokens). */
const pick = (fd: FormData, ...keys: string[]) => Object.fromEntries(keys.map((k) => [k, str(fd, k)]));

// ---------- session ----------

export async function login(_: ActionState, fd: FormData): Promise<ActionState> {
  try {
    const res = await api<{ access_token: string }>("/auth/login", {
      method: "POST",
      auth: false,
      body: { email: str(fd, "email"), password: String(fd.get("password") ?? "") },
    });
    await setSession(res.access_token);
  } catch (e) {
    if (e instanceof ApiError)
      return { ok: false, message: e.status === 422 ? "Enter a valid email and password." : e.message, values: pick(fd, "email") };
    throw e;
  }
  redirect("/");
}

export async function bootstrap(_: ActionState, fd: FormData): Promise<ActionState> {
  try {
    const res = await api<{ access_token: string }>("/auth/bootstrap", {
      method: "POST",
      auth: false,
      body: {
        agency_name: str(fd, "agency_name"),
        full_name: str(fd, "full_name") || null,
        email: str(fd, "email"),
        password: String(fd.get("password") ?? ""),
      },
    });
    await setSession(res.access_token);
  } catch (e) {
    if (e instanceof ApiError) return { ok: false, message: e.message, values: pick(fd, "agency_name", "full_name", "email") };
    throw e;
  }
  redirect("/settings");
}

export async function logout() {
  await clearSession();
  redirect("/login");
}

// ---------- approvals ----------

export async function approveRecommendation(recId: string): Promise<{ ok: boolean; message: string; result?: GatewayResult }> {
  try {
    const result = await api<GatewayResult>(`/recommendations/${recId}/approve`, { method: "POST" });
    // No refresh() here: the card stays on screen to show the gateway's checks; the user closes it.
    const message =
      result.status === "succeeded"
        ? "Done. The change was applied on Meta and verified."
        : result.status === "blocked"
          ? "Blocked by the Safety Gateway. Nothing was changed on Meta."
          : result.status === "unverified"
            ? "Meta did not confirm in time. The system will check the real state before any retry."
            : `The change failed on Meta: ${result.error ?? "unknown error"}`;
    return { ok: result.status === "succeeded", message, result };
  } catch (e) {
    if (e instanceof ApiError) return { ok: false, message: e.message };
    throw e;
  }
}

export async function rejectRecommendation(recId: string, note: string): Promise<ActionState> {
  return attempt(async () => {
    await api(`/recommendations/${recId}/reject`, { method: "POST", body: { note: note.trim() || null } });
    return "Rejected.";
  });
}

// ---------- agents & reports ----------

export async function runAgents(clientId: string): Promise<ActionState> {
  return attempt(async () => {
    const res = await api<{ optimize?: { recommendations_created?: unknown[]; skipped?: string } }>(`/agents/run/${clientId}`, {
      method: "POST",
      body: { sync: true, report: false },
    });
    if (typeof res.optimize?.skipped === "string") return `Analysis skipped: ${res.optimize.skipped}.`;
    const created = res.optimize?.recommendations_created?.length ?? 0;
    return `Agents finished: ${created} new suggestion(s).`;
  });
}

export async function investigateAdset(clientId: string, adsetId: string): Promise<ActionState> {
  // Real AI calls (usually 2-4). The backend enforces INVESTIGATOR_MAX_PER_DAY, so repeated clicks are capped.
  return attempt(async () => {
    const inv = await api<Investigation>(`/clients/${clientId}/adsets/${adsetId}/investigate`, { method: "POST" });
    if (inv.status !== "completed") return `The AI could not finish: ${inv.error ?? "unknown error"}.`;
    return `Diagnosis: ${inv.root_cause_label} (${inv.confidence} confidence).`;
  });
}

export async function writeDailyReport(clientId: string): Promise<ActionState> {
  // May use one AI call. The backend reuses yesterday's text if the numbers are unchanged
  // and stops at LLM_MAX_CALLS_PER_DAY, so repeated clicks cannot run up the bill.
  return attempt(async () => {
    const r = await api<{ generated_by: string }>(`/clients/${clientId}/reports/daily`, { method: "POST" });
    return r.generated_by === "llm" ? "Summary written by AI." : "Summary written from the template (AI off, capped or unavailable).";
  });
}

export async function syncNow(clientId?: string): Promise<ActionState> {
  return attempt(async () => {
    await api("/meta/sync", { method: "POST", body: { client_id: clientId ?? null, wait: true } });
    return "Synced with Meta.";
  });
}

// ---------- leads ----------

export async function setLeadStatus(leadId: string, status: string): Promise<ActionState> {
  return attempt(async () => {
    await api(`/leads/${leadId}`, { method: "PATCH", body: { status } });
    return "Saved.";
  });
}

/** Contact details are decrypted only on request; the backend records who looked. */
export async function revealLead(leadId: string): Promise<{ ok: boolean; message: string; lead?: Lead }> {
  try {
    const lead = await api<Lead>(`/leads/${leadId}?reveal=true`);
    return { ok: true, message: "", lead };
  } catch (e) {
    if (e instanceof ApiError) return { ok: false, message: e.message };
    throw e;
  }
}

// ---------- policy ----------

export async function savePolicy(clientId: string, _: ActionState, fd: FormData): Promise<ActionState> {
  // On a validation error the form refills from these, so the user keeps every edit.
  const echo = Object.fromEntries(Object.keys(POLICY_FIELDS).map((k) => [k, String(fd.get(k) ?? "")]));
  return attempt(async () => {
    // Start from the saved policy so fields this form does not show are kept as they are.
    const { policy } = await api<{ policy: Policy }>(`/clients/${clientId}/policy`);
    const next = structuredClone(policy) as unknown as Record<string, Record<string, unknown> | unknown>;
    for (const [path, kind] of Object.entries(POLICY_FIELDS)) {
      const raw = String(fd.get(path) ?? "").trim();
      let value: unknown;
      if (kind === "boolean") value = fd.get(path) === "on";
      else if (kind === "list") value = raw ? raw.split(",").map((s) => s.trim()).filter(Boolean) : [];
      else if (kind === "text") value = raw;
      else if (raw === "") {
        if (kind !== "optional_number") throw new ApiError(422, `${path.split(".").pop()} is required`);
        value = null;
      } else {
        value = Number(raw);
        if (!Number.isFinite(value as number)) throw new ApiError(422, `${path.split(".").pop()} must be a number`);
        if (kind === "integer") value = Math.round(value as number);
      }
      const [section, key] = path.includes(".") ? path.split(".") : [null, path];
      if (section) (next[section] as Record<string, unknown>)[key] = value;
      else next[key] = value;
    }
    (next.safety as Record<string, unknown>).require_approval = true; // MVP: a person approves every change
    const saved = await api<{ version: number }>(`/clients/${clientId}/policy`, { method: "PUT", body: next });
    return `Saved as version ${saved.version}. New rules apply from the next agent run.`;
  }, echo);
}

// ---------- settings ----------

export async function setKillSwitch(enabled: boolean, reason: string): Promise<ActionState> {
  return attempt(async () => {
    await api("/agency/kill-switch", { method: "POST", body: { enabled, reason: reason.trim() || null } });
    return enabled ? "Emergency stop is ON. No change can be made on Meta." : "Emergency stop is off.";
  });
}

export async function createClient(_: ActionState, fd: FormData): Promise<ActionState> {
  return attempt(async () => {
    await api("/clients", { method: "POST", body: { name: str(fd, "name"), industry: str(fd, "industry") || null } });
    return "Client added with default rules. Review its rules before relying on suggestions.";
  }, pick(fd, "name", "industry"));
}

export async function addConnection(_: ActionState, fd: FormData): Promise<ActionState> {
  return attempt(async () => {
    const res = await api<{ ad_accounts: unknown[]; missing_permissions: string[] }>("/meta/connections", {
      method: "POST",
      body: { label: str(fd, "label"), access_token: str(fd, "access_token") },
    });
    const missing = res.missing_permissions.length ? ` Missing permissions: ${res.missing_permissions.join(", ")}.` : "";
    return `Connected. Found ${res.ad_accounts.length} ad account(s).${missing}`;
  }, pick(fd, "label"));
}

export async function discoverAccounts(connId: string): Promise<ActionState> {
  return attempt(async () => {
    const accounts = await api<unknown[]>(`/meta/connections/${connId}/discover`, { method: "POST" });
    return `Found ${accounts.length} ad account(s).`;
  });
}

export async function revokeConnection(connId: string): Promise<ActionState> {
  return attempt(async () => {
    await api(`/meta/connections/${connId}`, { method: "DELETE" });
    return "Connection revoked and its token destroyed.";
  });
}

export async function linkAccount(accountId: string, clientId: string): Promise<ActionState> {
  return attempt(async () => {
    await api(`/meta/ad-accounts/${accountId}/link`, { method: "POST", body: { client_id: clientId || null } });
    return clientId ? "Linked." : "Unlinked.";
  });
}

export async function addUser(_: ActionState, fd: FormData): Promise<ActionState> {
  return attempt(async () => {
    await api("/auth/users", {
      method: "POST",
      body: {
        email: str(fd, "email"),
        full_name: str(fd, "full_name") || null,
        role: str(fd, "role"),
        password: String(fd.get("password") ?? ""),
      },
    });
    return "User added. Share the temporary password with them privately.";
  }, pick(fd, "email", "full_name", "role"));
}
