"use client";

import { Pencil } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { LoadError } from "@/components/load-error";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ApiError } from "@/lib/api/client";
import { type Matrix, type MatrixUpdate, splitProblems, useMatrix, useUpdateMatrix } from "@/lib/risk";

import { MatrixForm } from "./matrix-form";
import { MatrixGrid } from "./matrix-grid";
import { RiskLevelBadge } from "./risk-level-badge";

export function MatrixPanel({ editable }: { editable: boolean }) {
  const { data: matrix, isPending, error, refetch } = useMatrix();
  if (isPending) return <Skeleton role="status" className="h-96 w-full" aria-busy="true" aria-label="Loading the risk matrix" />;
  if (error || !matrix) return <LoadError what="the risk matrix" error={error} onRetry={() => void refetch()} />;
  return <MatrixView matrix={matrix} editable={editable} />;
}

function MatrixView({ matrix, editable }: { matrix: Matrix; editable: boolean }) {
  const [editing, setEditing] = useState(false);
  const [problems, setProblems] = useState<string[]>([]);
  const save = useUpdateMatrix();
  const heading = useRef<HTMLHeadingElement>(null);
  const editButton = useRef<HTMLButtonElement>(null);
  const wasEditing = useRef(false);
  useEffect(() => {
    if (editing) heading.current?.focus();
    else if (wasEditing.current) editButton.current?.focus();
    wasEditing.current = editing;
  }, [editing]);

  function close() {
    setProblems([]);
    setEditing(false);
  }

  function onSave(body: MatrixUpdate) {
    setProblems([]);
    save.mutate(body, {
      onSuccess: () => {
        toast.success("Matrix saved. Every rule's level now follows the new bands.");
        close();
      },
      onError: (e) => {
        if (e instanceof ApiError && e.status === 422) {
          setProblems(splitProblems(e.message));
          return;
        }
        toast.error(
          e instanceof ApiError && e.status === 409
            ? "Another admin changed the matrix while you were editing. Their version is shown now."
            : e.message,
        );
        if (e instanceof ApiError && e.status === 409) close();
      },
    });
  }

  const cells = matrix.cells.map((cell) => ({ ...cell, levels: [cell.level] }));
  const severity = [...matrix.severity].sort((a, b) => a.level - b.level);
  const likelihood = [...matrix.likelihood].sort((a, b) => a.level - b.level);

  return (
    <div className="flex flex-col gap-8">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex flex-col gap-1">
          <h2 ref={heading} tabIndex={-1} className="text-base font-semibold outline-none">
            {editing ? "Edit the risk matrix" : "Risk matrix"}
          </h2>
          <p className="text-sm text-muted-foreground">
            Version {matrix.version} · updated <time dateTime={matrix.updated_at}>{matrix.updated_at.slice(0, 10)}</time>.
            Rules and findings take their level from it.
          </p>
        </div>
        {editable && !editing && (
          <Button ref={editButton} variant="outline" size="sm" onClick={() => setEditing(true)}>
            <Pencil className="size-3.5" aria-hidden /> Edit matrix
          </Button>
        )}
      </div>

      {editing ? (
        <MatrixForm matrix={matrix} onSubmit={onSave} onCancel={close} saving={save.isPending} problems={problems} />
      ) : (
        <>
          <MatrixGrid caption="Risk level for each severity and likelihood" severity={severity} likelihood={likelihood} cells={cells} />

          <section className="flex flex-col gap-2" aria-labelledby="bands-heading">
            <h3 id="bands-heading" className="text-sm font-semibold">
              Score bands
            </h3>
            <ul className="flex flex-wrap gap-3 text-sm">
              {matrix.bands.map((band) => (
                <li key={band.level} className="flex items-center gap-2">
                  <RiskLevelBadge level={band.level} />
                  <span className="font-mono">
                    {band.min}–{band.max}
                  </span>
                </li>
              ))}
            </ul>
          </section>

          <section className="flex flex-col gap-2" aria-labelledby="severity-heading">
            <h3 id="severity-heading" className="text-sm font-semibold">
              Severity levels
            </h3>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Level</TableHead>
                  <TableHead>People</TableHead>
                  <TableHead>Environment</TableHead>
                  <TableHead>Asset</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {severity.map((item) => (
                  <TableRow key={item.level}>
                    <TableCell className="align-top">
                      <span className="font-mono">{item.level}</span> {item.label}
                    </TableCell>
                    <TableCell className="align-top whitespace-normal">{item.people}</TableCell>
                    <TableCell className="align-top whitespace-normal">{item.environment}</TableCell>
                    <TableCell className="align-top whitespace-normal">{item.asset}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </section>

          <section className="flex flex-col gap-2" aria-labelledby="likelihood-heading">
            <h3 id="likelihood-heading" className="text-sm font-semibold">
              Likelihood levels
            </h3>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Level</TableHead>
                  <TableHead>Description</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {likelihood.map((item) => (
                  <TableRow key={item.level}>
                    <TableCell className="align-top">
                      <span className="font-mono">{item.level}</span> {item.label}
                    </TableCell>
                    <TableCell className="align-top whitespace-normal">{item.description}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </section>
        </>
      )}
    </div>
  );
}
