"use client";

import { Plus } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useId, useState } from "react";

import { LoadError } from "@/components/load-error";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { canEditRisk, useRules, useTaxonomy } from "@/lib/risk";
import { useSession } from "@/lib/session";
import { cn } from "@/lib/utils";

import { MatrixPanel } from "./matrix-panel";
import { RulesTable } from "./rules-table";
import { TaxonomyView } from "./taxonomy-view";

const TABS = ["rules", "matrix", "taxonomy"] as const;
type Tab = (typeof TABS)[number];

/** The three views of the org's risk knowledge, with the open tab kept in the URL (?tab=). */
export function RiskRulesTabs() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const session = useSession();
  const editable = canEditRisk(session.data?.user.role);
  const requested = params.get("tab");
  const tab: Tab = TABS.includes(requested as Tab) ? (requested as Tab) : "rules";

  function open(next: string) {
    router.replace(next === "rules" ? pathname : `${pathname}?tab=${next}`, { scroll: false });
  }

  return (
    <Tabs value={tab} onValueChange={open} className="gap-6">
      <TabsList aria-label="Risk knowledge">
        <TabsTrigger value="rules">Rules</TabsTrigger>
        <TabsTrigger value="matrix">Risk matrix</TabsTrigger>
        <TabsTrigger value="taxonomy">Taxonomy</TabsTrigger>
      </TabsList>
      <TabsContent value="rules">
        <RulesPanel editable={editable} />
      </TabsContent>
      <TabsContent value="matrix">
        <MatrixPanel editable={editable} />
      </TabsContent>
      <TabsContent value="taxonomy">
        <TaxonomyPanel />
      </TabsContent>
    </Tabs>
  );
}

const STATUS = { all: undefined, active: true, off: false } as const;
type Status = keyof typeof STATUS;

function RulesPanel({ editable }: { editable: boolean }) {
  const [status, setStatus] = useState<Status>("all");
  const [search, setSearch] = useState("");
  const { data, isPending, isError, error, refetch } = useRules(STATUS[status]);
  const id = useId();
  const term = search.trim().toLowerCase();
  const rules = (data?.items ?? []).filter(
    (rule) => !term || [rule.name, rule.code, rule.hazard.name].some((text) => text.toLowerCase().includes(term)),
  );

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex flex-wrap items-end gap-3">
          <div className="flex flex-col gap-1.5">
            <label htmlFor={`${id}-search`} className="text-sm font-medium">
              Search rules
            </label>
            <Input
              id={`${id}-search`}
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Name, code or hazard"
              className="w-64"
            />
          </div>
          <div className="flex flex-col gap-1.5">
            <label htmlFor={`${id}-status`} className="text-sm font-medium">
              Status
            </label>
            <select
              id={`${id}-status`}
              value={status}
              onChange={(e) => setStatus(e.target.value as Status)}
              className={cn(
                "h-8 rounded-lg border border-input bg-transparent px-2.5 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 dark:bg-input/30",
              )}
            >
              <option value="all">All rules</option>
              <option value="active">Active</option>
              <option value="off">Switched off</option>
            </select>
          </div>
        </div>
        {editable && (
          <Button size="sm" asChild>
            <Link href="/risk-rules/new">
              <Plus className="size-3.5" aria-hidden /> New rule
            </Link>
          </Button>
        )}
      </div>

      {isPending ? (
        <Skeleton role="status" className="h-96 w-full" aria-busy="true" aria-label="Loading rules" />
      ) : isError ? (
        <LoadError what="the rules" error={error} onRetry={() => void refetch()} />
      ) : (
        <>
          <p className="text-sm text-muted-foreground" aria-live="polite">
            {rules.length === data.total ? `${data.total} rules` : `${rules.length} of ${data.total} rules`}
            {editable ? "" : ". Admins can edit them."}
          </p>
          <RulesTable rules={rules} />
        </>
      )}
    </div>
  );
}

function TaxonomyPanel() {
  const { data, isPending, isError, error, refetch } = useTaxonomy();
  if (isPending) return <Skeleton role="status" className="h-96 w-full" aria-busy="true" aria-label="Loading the taxonomy" />;
  if (isError || !data) return <LoadError what="the taxonomy" error={error} onRetry={() => void refetch()} />;
  return <TaxonomyView taxonomy={data} />;
}
