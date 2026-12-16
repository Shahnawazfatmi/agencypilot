import "server-only";
import { redirect } from "next/navigation";
import { cache } from "react";
import { getToken } from "./session";
import type { Me } from "./types";

/**
 * Server-side client for the FastAPI backend (backend-for-frontend pattern).
 * Every call runs on the Next.js server with the user's token from the httpOnly cookie,
 * so the backend keeps doing all tenant and role checks. Nothing here is cached: approvals
 * and leads must always be live.
 */
const BACKEND_URL = (process.env.BACKEND_URL ?? "http://localhost:8000").replace(/\/$/, "");

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

function errorMessage(body: unknown, status: number): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    // FastAPI/pydantic validation errors -> "field: message"
    return detail
      .map((d: { loc?: (string | number)[]; msg?: string }) => {
        const loc = (d.loc ?? []).filter((p) => p !== "body").join(".");
        return loc ? `${loc}: ${d.msg}` : String(d.msg);
      })
      .join("; ");
  }
  return `Request failed (${status})`;
}

type Options = { method?: string; body?: unknown; auth?: boolean };

export async function api<T>(path: string, { method = "GET", body, auth = true }: Options = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (auth) {
    const token = await getToken();
    if (!token) redirect("/login");
    headers.Authorization = `Bearer ${token}`;
  }
  if (body !== undefined) headers["Content-Type"] = "application/json";

  let res: Response;
  try {
    res = await fetch(`${BACKEND_URL}/api/v1${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
    });
  } catch {
    throw new ApiError(503, `Cannot reach the AgencyPilot backend at ${BACKEND_URL}. Is it running?`);
  }
  const data = res.status === 204 ? null : await res.json().catch(() => null);
  if (res.status === 401 && auth) redirect("/login?expired=1");
  if (!res.ok) throw new ApiError(res.status, errorMessage(data, res.status));
  return data as T;
}

/** Current user, memoised for one request so the layout and page share one backend call. */
export const getMe = cache(() => api<Me>("/auth/me"));

export const APPROVER_ROLES = ["owner", "admin", "media_buyer"];
export const ADMIN_ROLES = ["owner", "admin"];
export const PII_ROLES = ["owner", "admin", "media_buyer", "sales"];
