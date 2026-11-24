import type { Metadata } from "next";

import { DocumentsTable } from "@/components/documents/documents-table";
import { UploadDropzone } from "@/components/documents/upload-dropzone";
import { PageHeader } from "@/components/page-header";

export const metadata: Metadata = { title: "Documents" };

export default function DocumentsPage() {
  return (
    <>
      <PageHeader
        title="Documents"
        description="Incident reports, procedures, permits and JSAs. Each upload is validated, split into sections, and indexed for search. Status updates live."
      />
      <div className="flex flex-col gap-6">
        <UploadDropzone />
        <DocumentsTable />
      </div>
    </>
  );
}
