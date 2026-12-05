import type { Metadata } from "next";
import { Suspense } from "react";

import { IncidentsTable } from "@/components/incidents/incidents-table";
import { PageHeader } from "@/components/page-header";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "Incident Library" };

export default function IncidentsPage() {
  return (
    <>
      <PageHeader
        title="Incident Library"
        description="Incidents extracted from your reports and incident log. Every value links to its source, with a confidence computed by rule, and reviewers can verify or correct each one."
      />
      {/* The table keeps its filters in the URL (?site_id=…), read with useSearchParams. */}
      <Suspense fallback={<Skeleton className="h-96 w-full" />}>
        <IncidentsTable />
      </Suspense>
    </>
  );
}
