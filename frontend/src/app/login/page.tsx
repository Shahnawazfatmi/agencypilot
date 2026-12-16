import type { Metadata } from "next";
import Link from "next/link";
import { LoginForm } from "./login-form";

export const metadata: Metadata = { title: "Log in" };

export default function LoginPage() {
  return (
    <main className="flex min-h-screen items-center justify-center px-4">
      <div className="w-full max-w-sm">
        <div className="mb-6 text-center">
          <p className="text-xl font-semibold">AgencyPilot</p>
          <p className="mt-1 text-sm text-muted">Meta Lead Ads, monitored and safely optimised</p>
        </div>
        <div className="rounded-lg border border-line bg-surface p-6">
          <LoginForm />
        </div>
        <p className="mt-4 text-center text-sm text-muted">
          First time here?{" "}
          <Link href="/setup" className="font-medium text-accent hover:underline">
            Set up your agency
          </Link>
        </p>
      </div>
    </main>
  );
}
