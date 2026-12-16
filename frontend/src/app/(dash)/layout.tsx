import Link from "next/link";
import { Suspense } from "react";
import { logout } from "@/app/actions";
import { NavLinks } from "@/components/client-ui";
import { StatusIcon } from "@/components/ui";
import { getMe } from "@/lib/api";
import { NAV, navLinkClass } from "@/lib/nav";

const ROLE_LABEL: Record<string, string> = {
  owner: "Owner",
  admin: "Admin",
  media_buyer: "Media buyer",
  analyst: "Analyst",
  sales: "Sales",
};

export default function DashLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 flex h-screen w-56 shrink-0 flex-col border-r border-line bg-surface px-3 py-5">
        <Link href="/" className="mb-6 px-3 text-lg font-semibold tracking-tight">
          AgencyPilot
        </Link>
        <Suspense fallback={<StaticNav />}>
          <NavLinks />
        </Suspense>
        <div className="mt-auto border-t border-line pt-4">
          <Suspense fallback={<div className="h-14" />}>
            <UserBox />
          </Suspense>
        </div>
      </aside>
      <div className="min-w-0 flex-1">
        <Suspense fallback={null}>
          <KillSwitchBanner />
        </Suspense>
        <main className="mx-auto max-w-7xl px-8 py-8">{children}</main>
      </div>
    </div>
  );
}

/** Same links without the "current page" highlight, shown until the URL is known. */
function StaticNav() {
  return (
    <nav className="flex flex-col gap-0.5" aria-label="Main">
      {NAV.map((item) => (
        <Link key={item.href} href={item.href} className={navLinkClass(false)}>
          {item.label}
        </Link>
      ))}
    </nav>
  );
}

async function UserBox() {
  const me = await getMe();
  return (
    <div className="px-3 text-sm">
      <p className="truncate font-medium" title={me.agency.name}>
        {me.agency.name}
      </p>
      <p className="truncate text-muted" title={me.email}>
        {me.email}
      </p>
      <p className="text-muted">{ROLE_LABEL[me.role] ?? me.role}</p>
      <form action={logout} className="mt-2">
        <button type="submit" className="text-sm font-medium text-accent hover:underline">
          Log out
        </button>
      </form>
    </div>
  );
}

async function KillSwitchBanner() {
  const me = await getMe();
  if (!me.agency.kill_switch) return null;
  return (
    <div role="alert" className="flex items-center gap-2 border-b border-critical/30 bg-critical-soft px-8 py-2.5 text-sm text-critical-text">
      <StatusIcon tone="critical" className="h-4 w-4" />
      <span>
        <strong>Emergency stop is ON.</strong> The Safety Gateway blocks every change on Meta for all clients.{" "}
        <Link href="/settings" className="underline">
          Turn it off in Settings
        </Link>
      </span>
    </div>
  );
}
