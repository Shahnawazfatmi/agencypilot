import Link from "next/link";
import { Suspense } from "react";
import { PageHeader, Skeleton } from "@/components/ui";
import { ADMIN_ROLES, api, getMe } from "@/lib/api";
import type { Client, Policy } from "@/lib/types";
import { PolicyForm } from "./policy-form";

export const metadata = { title: "Rules" };

type Props = { params: Promise<{ id: string }> };

export default function PolicyPage({ params }: Props) {
  return (
    <Suspense fallback={<Skeleton rows={6} />}>
      <PolicyView params={params} />
    </Suspense>
  );
}

async function PolicyView({ params }: Props) {
  const { id } = await params;
  const [me, client, current] = await Promise.all([
    getMe(),
    api<Client>(`/clients/${id}`),
    api<{ version: number; policy: Policy }>(`/clients/${id}/policy`),
  ]);
  return (
    <>
      <PageHeader
        title={`Rules · ${client.name}`}
        description={
          <>
            The rulebook the agents and the Safety Gateway follow for this client (version {current.version}). Set the
            targets from the client&apos;s real economics.{" "}
            <Link href={`/clients/${id}`} className="text-accent underline">
              Back to client
            </Link>
          </>
        }
      />
      <PolicyForm clientId={id} policy={current.policy} canEdit={ADMIN_ROLES.includes(me.role)} />
    </>
  );
}
