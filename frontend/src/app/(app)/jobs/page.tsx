import type { Metadata } from "next";
import { Suspense } from "react";

import { AssessmentsList } from "@/components/jobs/assessments-list";
import { PageHeader } from "@/components/page-header";
import { RiskDisclaimer } from "@/components/risk-disclaimer";

export const metadata: Metadata = { title: "Job Risk Analysis" };

export default function Page() {
  return (
    <>
      <PageHeader
        title="Job Risk Analysis"
        description="Describe a planned job and get a risk briefing: flagged activity interactions, why they were flagged, and similar past incidents. Deterministic rules find the risks; AI only explains them and suggests candidates for a reviewer."
      />
      <RiskDisclaimer />
      {/* useSearchParams needs a Suspense boundary for static rendering. */}
      <Suspense>
        <AssessmentsList />
      </Suspense>
    </>
  );
}
