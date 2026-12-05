import type { Metadata } from "next";
import { Suspense } from "react";

import { DocumentViewer } from "@/components/documents/document-viewer";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "Document viewer" };

export default async function DocumentViewerPage({ params }: PageProps<"/documents/[id]/view">) {
  const { id } = await params;
  return (
    // The viewer reads ?chunk=…&page=… from the URL.
    <Suspense fallback={<Skeleton className="h-96 w-full" />}>
      <DocumentViewer id={id} />
    </Suspense>
  );
}
