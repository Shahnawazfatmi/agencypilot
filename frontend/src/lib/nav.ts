export const NAV = [
  { href: "/", label: "Overview" },
  { href: "/approvals", label: "Approvals" },
  { href: "/investigations", label: "AI investigations" },
  { href: "/leads", label: "Leads" },
  { href: "/activity", label: "Activity" },
  { href: "/settings", label: "Settings" },
];

export const navLinkClass = (active: boolean) =>
  `rounded-md px-3 py-2 text-sm font-medium ${active ? "bg-accent-soft text-accent" : "text-muted hover:bg-canvas hover:text-ink"}`;
