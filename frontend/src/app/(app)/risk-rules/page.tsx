import type { Metadata } from "next";
import { Suspense } from "react";

import { PageHeader } from "@/components/page-header";
import { RiskDisclaimer } from "@/components/risk-disclaimer";
import { RiskRulesTabs } from "@/components/risk/risk-rules-tabs";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "Risk Rules" };

export default function Page() {
  return (
    <>
      <PageHeader
        title="Risk Rules"
        description="The activity and hazard taxonomy, interaction rules and the 5×5 risk matrix that drive job analysis. Rules are data, not prompt text: changing one needs no code change. Everyone can read them; admins can edit them."
      />
      <RiskDisclaimer />
      {/* The open tab is kept in the URL (?tab=matrix), read with useSearchParams. */}
      <Suspense fallback={<Skeleton className="h-96 w-full" />}>
        <RiskRulesTabs />
      </Suspense>
    </>
  );
}
