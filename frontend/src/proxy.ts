import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

/**
 * Optimistic check only: no session cookie -> send to /login.
 * Real authorisation happens in the backend on every API call (an expired or forged
 * cookie is rejected there and the user is sent back to /login).
 */
const PUBLIC_PATHS = ["/login", "/setup"];

export function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;
  if (PUBLIC_PATHS.some((p) => pathname === p || pathname.startsWith(`${p}/`))) return NextResponse.next();
  if (!request.cookies.has("ap_session")) {
    const url = new URL("/login", request.url);
    return NextResponse.redirect(url);
  }
  return NextResponse.next();
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico|.*\\.(?:png|jpg|svg|ico|webp)$).*)"],
};
