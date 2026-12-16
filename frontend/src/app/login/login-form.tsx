"use client";

import { useActionState } from "react";
import { login } from "@/app/actions";
import { ActionMessage, SubmitButton } from "@/components/client-ui";
import { input, label } from "@/components/ui";

export function LoginForm() {
  const [state, action] = useActionState(login, null);
  return (
    <form action={action} className="space-y-4">
      <div>
        <label htmlFor="email" className={label}>
          Email
        </label>
        <input id="email" name="email" type="email" autoComplete="email" required defaultValue={state?.values?.email} className={input} />
      </div>
      <div>
        <label htmlFor="password" className={label}>
          Password
        </label>
        <input id="password" name="password" type="password" autoComplete="current-password" required className={input} />
      </div>
      <ActionMessage state={state} />
      <SubmitButton pendingText="Logging in…">Log in</SubmitButton>
    </form>
  );
}
