import type { Metadata } from "next";
import { Suspense } from "react";

import { AssessmentDetail } from "@/components/jobs/assessment-detail";

export const metadata: Metadata = { title: "Assessment" };

export default async function Page({ params }: PageProps<"/jobs/[id]">) {
  const { id } = await params;
  // useSearchParams (the current step) needs a Suspense boundary.
  return (
    <Suspense>
      <AssessmentDetail id={id} />
    </Suspense>
  );
}
