import type { Metadata } from "next";

import { NewAssessment } from "@/components/jobs/new-assessment";
import { PageHeader } from "@/components/page-header";
import { RiskDisclaimer } from "@/components/risk-disclaimer";

export const metadata: Metadata = { title: "New assessment" };

export default function Page() {
  return (
    <>
      <PageHeader title="New assessment" description="A pre-job risk briefing in seven short steps." />
      <RiskDisclaimer />
      <NewAssessment />
    </>
  );
}
