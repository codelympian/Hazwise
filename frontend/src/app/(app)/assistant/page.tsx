import type { Metadata } from "next";
import { Suspense } from "react";

import { AssistantView } from "@/components/assistant/assistant-view";
import { PageHeader } from "@/components/page-header";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "HSE Assistant" };

export default function Page() {
  return (
    <>
      <PageHeader
        title="HSE Assistant"
        description="Ask questions about your safety documents. Answers are grounded in, and cited from, those documents."
      />
      {/* AssistantView reads the selected conversation from the URL (?c=…). */}
      <Suspense fallback={<Skeleton className="h-96 w-full" />}>
        <AssistantView />
      </Suspense>
    </>
  );
}
