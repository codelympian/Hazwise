"use client";

import type { ReactNode } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { LoadError } from "@/components/load-error";
import { Skeleton } from "@/components/ui/skeleton";
import { useAiSettings, useSession, useSetTechnicalDetails } from "@/lib/session";

const CHECK = "size-4 shrink-0 accent-primary disabled:opacity-50";

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[9rem_1fr] items-baseline gap-4 py-2 text-sm">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </div>
  );
}

/** "Show technical details" (ADR-090). Admins always see them, so they get a note, not a switch. */
function TechnicalDetailsCard({ isAdmin, on }: { isAdmin: boolean; on: boolean }) {
  const setTechnical = useSetTechnicalDetails();
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Technical details</CardTitle>
        <CardDescription>
          The chunk list on each document page, and the model, tokens, cost and time under each assistant answer.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {isAdmin ? (
          <p className="text-sm text-muted-foreground">As an admin, you always see technical details.</p>
        ) : (
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              className={CHECK}
              checked={on}
              disabled={setTechnical.isPending}
              onChange={(e) =>
                setTechnical.mutate(e.target.checked, { onError: (error) => toast.error(error.message) })
              }
            />
            Show technical details
          </label>
        )}
      </CardContent>
    </Card>
  );
}

/** Which provider and model this deployment runs. Admins only; the API refuses everyone else. */
function AiProviderCard() {
  const info = useAiSettings(true);
  const mock = info.data?.llm_provider === "mock";
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">AI provider</CardTitle>
        <CardDescription>Configured on the server via environment variables. Only admins see this.</CardDescription>
      </CardHeader>
      <CardContent>
        {info.isError && (
          <LoadError what="the provider status" error={info.error} onRetry={() => void info.refetch()} />
        )}
        {info.isPending && <Skeleton className="h-32 w-full" />}
        {info.data && (
          <>
            <dl className="divide-y">
              <Row label="LLM provider">
                <span className="font-mono">{info.data.llm_provider}</span>
                {mock && (
                  <Badge variant="outline" className="ml-2 border-warning-foreground/30 bg-warning text-warning-foreground">
                    Mock mode
                  </Badge>
                )}
              </Row>
              <Row label="Embedding model">
                <span className="font-mono">{info.data.embedding_model}</span>
              </Row>
              <Row label="Environment">
                <span className="font-mono">{info.data.app_env}</span>
              </Row>
            </dl>
            {/* Outside the list: a <dl> may hold only dt/dd groups (axe, Phase 8). */}
            {mock && (
              <p className="border-t pt-3 text-xs text-muted-foreground">
                The mock provider returns deterministic placeholder text prefixed with [MOCK], so the app runs
                without an API key. Set LLM_PROVIDER to anthropic or openai, plus the matching API key, to use a
                real model.
              </p>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}

export function SettingsPanels() {
  const session = useSession();
  const isAdmin = session.data?.user.role === "admin";

  return (
    <div className="grid max-w-4xl gap-6 lg:grid-cols-2">
      <Card>
        <CardHeader>
          <CardTitle className="text-base">Profile</CardTitle>
          <CardDescription>Your account in this organization.</CardDescription>
        </CardHeader>
        <CardContent>
          {session.data ? (
            <dl className="divide-y">
              <Row label="Name">{session.data.user.full_name}</Row>
              <Row label="Email">{session.data.user.email}</Row>
              <Row label="Role">
                <Badge variant="secondary" className="capitalize">
                  {session.data.user.role}
                </Badge>
              </Row>
              <Row label="Organization">{session.data.organization.name}</Row>
            </dl>
          ) : (
            <Skeleton className="h-32 w-full" />
          )}
        </CardContent>
      </Card>

      {session.data && <TechnicalDetailsCard isAdmin={isAdmin} on={session.data.show_technical_details} />}
      {/* Non-admins see no AI section at all (ADR-090); the mock banner covers placeholder answers. */}
      {isAdmin && <AiProviderCard />}
    </div>
  );
}
