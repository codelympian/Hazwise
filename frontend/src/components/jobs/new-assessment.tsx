"use client";

import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useCreateAssessment } from "@/lib/assessments";

import { DetailsForm } from "./details-form";

export function NewAssessment() {
  const router = useRouter();
  const create = useCreateAssessment();

  return (
    <div className="flex flex-col gap-4">
      <Link href="/jobs" className="flex w-fit items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="size-3.5" aria-hidden /> Assessment history
      </Link>
      <Card>
        <CardHeader>
          <CardTitle className="text-base">
            <h2>Step 1 of 7: Job details</h2>
          </CardTitle>
          <CardDescription>
            Start with what the job is. Next you list its activities, then the safeguards already in place.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <DetailsForm
            onSubmit={(values) =>
              create.mutate({ ...values, existing_controls: "", controls_in_place: [], permits: [] }, {
                onSuccess: (saved) => router.push(`/jobs/${saved.id}?step=activities`),
              })
            }
            saving={create.isPending || create.isSuccess}
            submitLabel="Create and add activities"
            serverError={create.error?.message ?? null}
          />
        </CardContent>
      </Card>
    </div>
  );
}
