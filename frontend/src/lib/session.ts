import "server-only";
import { cookies } from "next/headers";

/** The backend JWT lives only in this httpOnly cookie: browser JavaScript can never read it. */
export const SESSION_COOKIE = "ap_session";
export const SESSION_MAX_AGE_SECONDS = 12 * 60 * 60; // matches backend JWT_EXPIRE_MINUTES=720

export async function getToken(): Promise<string | undefined> {
  return (await cookies()).get(SESSION_COOKIE)?.value;
}

export async function setSession(token: string) {
  (await cookies()).set(SESSION_COOKIE, token, {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.COOKIE_SECURE ? process.env.COOKIE_SECURE === "true" : process.env.NODE_ENV === "production",
    path: "/",
    maxAge: SESSION_MAX_AGE_SECONDS,
  });
}

export async function clearSession() {
  (await cookies()).delete(SESSION_COOKIE);
}
