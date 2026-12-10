"use client";

import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { LoadError } from "@/components/load-error";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api/client";
import { canEditRisk, type RuleCreate, splitProblems, useCreateRule, useMatrix, useTaxonomy } from "@/lib/risk";
import { useSession } from "@/lib/session";

import { RuleForm } from "./rule-form";

export function NewRule() {
  const session = useSession();
  const taxonomy = useTaxonomy();
  const matrix = useMatrix();
  const create = useCreateRule();
  const router = useRouter();
  const [problems, setProblems] = useState<string[]>([]);

  const back = (
    <Link href="/risk-rules" className="flex w-fit items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
      <ArrowLeft className="size-3.5" aria-hidden /> Risk Rules
    </Link>
  );

  if (session.isPending || taxonomy.isPending) {
    return <Skeleton role="status" className="h-96 w-full" aria-busy="true" aria-label="Loading the rule form" />;
  }
  if (!canEditRisk(session.data?.user.role)) {
    return (
      <div className="flex flex-col items-start gap-3">
        {back}
        <p className="text-sm text-muted-foreground">Only admins can add rules. You can read every rule on the Risk Rules page.</p>
      </div>
    );
  }
  if (taxonomy.isError || !taxonomy.data) {
    return (
      <div className="flex flex-col gap-3">
        {back}
        {/* The form's dropdowns come from the taxonomy: without it a rule can't be built. */}
        <LoadError what="the taxonomy the rule form needs" error={taxonomy.error} onRetry={() => void taxonomy.refetch()} />
      </div>
    );
  }

  function onCreate(body: RuleCreate) {
    setProblems([]);
    create.mutate(body, {
      onSuccess: (rule) => {
        toast.success(`Rule ${rule.code} created.`);
        router.push(`/risk-rules/${rule.id}`);
      },
      onError: (e) => {
        // 422: the seed checks failed; 409: the code is taken. Both belong beside the form.
        if (e instanceof ApiError && (e.status === 422 || e.status === 409)) setProblems(splitProblems(e.message));
        else toast.error(e.message);
      },
    });
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-3">
        {back}
        <h1 className="text-xl font-semibold tracking-tight">New rule</h1>
      </div>
      <Card>
        <CardHeader>
          <CardTitle className="text-base">
            <h2>Rule details</h2>
          </CardTitle>
          <CardDescription>
            A rule is a real interaction between activities, or a missing safeguard check. A single activity&apos;s own hazard
            is already covered by the taxonomy.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <RuleForm
            taxonomy={taxonomy.data}
            matrix={matrix.data}
            onSubmit={onCreate}
            onCancel={() => router.push("/risk-rules")}
            saving={create.isPending}
            problems={problems}
          />
        </CardContent>
      </Card>
    </div>
  );
}
