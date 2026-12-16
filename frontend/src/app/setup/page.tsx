import type { Metadata } from "next";
import Link from "next/link";
import { SetupForm } from "./setup-form";

export const metadata: Metadata = { title: "Set up" };

export default function SetupPage() {
  return (
    <main className="flex min-h-screen items-center justify-center px-4 py-10">
      <div className="w-full max-w-md">
        <div className="mb-6 text-center">
          <p className="text-xl font-semibold">Set up AgencyPilot</p>
          <p className="mt-1 text-sm text-muted">
            One-time step: creates your agency and its owner account. It is switched off once an agency exists.
          </p>
        </div>
        <div className="rounded-lg border border-line bg-surface p-6">
          <SetupForm />
        </div>
        <p className="mt-4 text-center text-sm text-muted">
          Already set up?{" "}
          <Link href="/login" className="font-medium text-accent hover:underline">
            Log in
          </Link>
        </p>
      </div>
    </main>
  );
}
