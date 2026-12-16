"use client";

import { useActionState } from "react";
import { bootstrap } from "@/app/actions";
import { ActionMessage, SubmitButton } from "@/components/client-ui";
import { input, label } from "@/components/ui";

export function SetupForm() {
  const [state, action] = useActionState(bootstrap, null);
  return (
    <form action={action} className="space-y-4">
      <div>
        <label htmlFor="agency_name" className={label}>
          Agency name
        </label>
        <input id="agency_name" name="agency_name" required minLength={2} defaultValue={state?.values?.agency_name} className={input} />
      </div>
      <div>
        <label htmlFor="full_name" className={label}>
          Your name
        </label>
        <input id="full_name" name="full_name" autoComplete="name" defaultValue={state?.values?.full_name} className={input} />
      </div>
      <div>
        <label htmlFor="email" className={label}>
          Email
        </label>
        <input id="email" name="email" type="email" autoComplete="email" required defaultValue={state?.values?.email} className={input} />
      </div>
      <div>
        <label htmlFor="password" className={label}>
          Password <span className="font-normal text-muted">(at least 10 characters)</span>
        </label>
        <input id="password" name="password" type="password" autoComplete="new-password" required minLength={10} className={input} />
      </div>
      <ActionMessage state={state} />
      <SubmitButton pendingText="Creating…">Create agency</SubmitButton>
    </form>
  );
}
