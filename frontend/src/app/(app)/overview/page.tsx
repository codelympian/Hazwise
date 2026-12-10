import type { Metadata } from "next";

import { OverviewView } from "@/components/overview/overview-view";
import { PageHeader } from "@/components/page-header";

export const metadata: Metadata = { title: "Overview" };

export default function Page() {
  return (
    <>
      <PageHeader
        title="Overview"
        description="What to do next, document processing, recent incidents and assessments that need attention."
      />
      <OverviewView />
    </>
  );
}
