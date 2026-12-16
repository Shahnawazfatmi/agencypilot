"use client";

import { ErrorNote, btnSecondary } from "@/components/ui";

export default function DashError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  // In production Next.js hides server error text; show a useful hint instead.
  const message =
    process.env.NODE_ENV === "development" || /backend|reach/i.test(error.message)
      ? error.message
      : "The page could not load. Check that the backend is running, then try again.";
  return (
    <div className="space-y-4">
      <ErrorNote title="This page could not load" message={message} />
      <button type="button" className={btnSecondary} onClick={reset}>
        Try again
      </button>
    </div>
  );
}
