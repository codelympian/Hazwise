import { screen } from "@testing-library/react";
import type { ReactElement, ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithQuery } from "@/test/render";

// Every request stays in flight, so each view shows its loading placeholder.
const api = vi.hoisted(() => {
  const pending = () => new Promise(() => {});
  return { GET: vi.fn(pending), POST: vi.fn(pending), PATCH: vi.fn(pending), PUT: vi.fn(pending) };
});
vi.mock("@/lib/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api/client")>()),
  api,
}));

const search = vi.hoisted(() => ({ value: "" }));
vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useSearchParams: () => new URLSearchParams(search.value),
  useRouter: () => ({ replace: vi.fn(), push: vi.fn(), refresh: vi.fn() }),
}));
vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a>,
}));

const { DocumentDetail } = await import("./documents/document-detail");
const { DocumentsTable } = await import("./documents/documents-table");
const { IncidentDetail } = await import("./incidents/incident-detail");
const { IncidentsTable } = await import("./incidents/incidents-table");
const { SimilarIncidents } = await import("./incidents/similar-incidents");
const { MatrixPanel } = await import("./risk/matrix-panel");
const { NewRule } = await import("./risk/new-rule");
const { RiskRulesTabs } = await import("./risk/risk-rules-tabs");
const { RuleDetail } = await import("./risk/rule-detail");
const { AppShell } = await import("./shell/app-shell");

beforeEach(() => {
  search.value = "";
});

// A placeholder is announced only if it has a role that can carry a name: a
// plain div with aria-label is silent to screen readers (WCAG 4.1.2).
const placeholders: [string, () => ReactElement, string, string?][] = [
  ["the app shell", () => <AppShell>page</AppShell>, "Loading"],
  ["the documents table", () => <DocumentsTable />, "Loading documents"],
  ["a document", () => <DocumentDetail id="d1" />, "Loading document"],
  ["the incidents table", () => <IncidentsTable />, "Loading incidents"],
  ["an incident", () => <IncidentDetail id="i1" />, "Loading incident"],
  ["similar incidents", () => <SimilarIncidents id="i1" />, "Loading similar incidents"],
  ["the rules list", () => <RiskRulesTabs />, "Loading rules"],
  ["the taxonomy", () => <RiskRulesTabs />, "Loading the taxonomy", "tab=taxonomy"],
  ["the risk matrix", () => <MatrixPanel editable={false} />, "Loading the risk matrix"],
  ["a rule", () => <RuleDetail id="r1" />, "Loading rule"],
  ["the new rule form", () => <NewRule />, "Loading the rule form"],
];

describe("loading placeholders", () => {
  it.each(placeholders)("tell screen readers %s is loading", async (_, view, name, query = "") => {
    search.value = query;
    renderWithQuery(view());
    expect(await screen.findByRole("status", { name })).toHaveAttribute("aria-busy", "true");
  });
});
