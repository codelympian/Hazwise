import { Info } from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";

/** Why incident extraction created no incident for this document (e.g. a volume of several). */
export function ExtractionNote({ note }: { note: string | null | undefined }) {
  if (!note) return null;
  return (
    // A standing fact about the document, not an event: role="note" isn't announced on load.
    <Alert role="note">
      <Info aria-hidden />
      <AlertTitle>No incident created</AlertTitle>
      <AlertDescription>{note}</AlertDescription>
    </Alert>
  );
}
