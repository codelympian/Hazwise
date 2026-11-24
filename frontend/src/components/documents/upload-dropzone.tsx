"use client";

import { Upload } from "lucide-react";
import { type DragEvent, useRef, useState } from "react";
import { toast } from "sonner";

import { ACCEPTED_EXTENSIONS, checkFile, MAX_UPLOAD_MB, useUploadDocument } from "@/lib/documents";
import { cn } from "@/lib/utils";

export function UploadDropzone() {
  const inputRef = useRef<HTMLInputElement>(null);
  const upload = useUploadDocument();
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);

  async function handleFiles(files: FileList | File[]) {
    const list = Array.from(files);
    if (list.length === 0) return;
    setBusy(true);
    let uploaded = 0;
    for (const file of list) {
      const problem = checkFile(file);
      if (problem) {
        toast.error(problem);
        continue;
      }
      try {
        await upload.mutateAsync(file);
        uploaded += 1;
      } catch (error) {
        toast.error(`${file.name}: ${error instanceof Error ? error.message : "upload failed"}`);
      }
    }
    setBusy(false);
    if (uploaded > 0) {
      toast.success(`${uploaded} file${uploaded === 1 ? "" : "s"} uploaded. Processing has started.`);
    }
    if (inputRef.current) inputRef.current.value = "";
  }

  function onDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragging(false);
    void handleFiles(event.dataTransfer.files);
  }

  return (
    <div
      onDragOver={(event) => {
        event.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={onDrop}
      className={cn(
        "flex flex-col items-center gap-2 rounded-lg border border-dashed px-6 py-8 text-center transition-colors",
        dragging ? "border-primary bg-accent" : "bg-card",
      )}
    >
      <Upload className="size-5 text-muted-foreground" aria-hidden />
      <p className="text-sm">
        Drag files here, or{" "}
        <button
          type="button"
          className="font-medium text-primary underline-offset-4 hover:underline disabled:opacity-50"
          onClick={() => inputRef.current?.click()}
          disabled={busy}
        >
          choose files
        </button>
      </p>
      <p className="text-xs text-muted-foreground">
        PDF, DOCX, TXT or CSV, up to {MAX_UPLOAD_MB} MB each. Files are checked by content, not just
        their extension.
      </p>
      {busy && <p className="text-xs text-muted-foreground" role="status">Uploading…</p>}
      <input
        ref={inputRef}
        type="file"
        multiple
        accept={ACCEPTED_EXTENSIONS.join(",")}
        className="sr-only"
        aria-label="Choose files to upload"
        onChange={(event) => event.target.files && void handleFiles(event.target.files)}
      />
    </div>
  );
}
