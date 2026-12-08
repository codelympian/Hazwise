import type { Metadata } from "next";
import { Suspense } from "react";

import { AnalyticsView } from "@/components/analytics/analytics-view";
import { PageHeader } from "@/components/page-header";

export const metadata: Metadata = { title: "Analytics" };

export default function Page() {
  return (
    <>
      <PageHeader
        title="Analytics"
        description="Trends counted directly from your incident data. Every number comes from the database, never from AI."
      />
      {/* The filters live in the URL; useSearchParams needs a Suspense boundary. */}
      <Suspense>
        <AnalyticsView />
      </Suspense>
    </>
  );
}
