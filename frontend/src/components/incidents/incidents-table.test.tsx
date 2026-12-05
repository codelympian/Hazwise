import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { IncidentsTable } from "./incidents-table";

// A tiny in-memory router: replace() changes the URL and re-renders readers a
// moment later, like Next's router (a navigation is a transition, not a sync
// update), so the table's URL handling runs for real.
const nav = vi.hoisted(() => {
  let qs = "";
  const listeners = new Set<() => void>();
  return {
    get: () => qs,
    set(next: string) {
      qs = next;
      listeners.forEach((listener) => listener());
    },
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    replaced: [] as string[],
  };
});

vi.mock("next/navigation", async () => {
  const { useSyncExternalStore } = await import("react");
  return {
    usePathname: () => "/incidents",
    useSearchParams: () => new URLSearchParams(useSyncExternalStore(nav.subscribe, nav.get)),
    useRouter: () => ({
      replace: (url: string) => {
        nav.replaced.push(url);
        setTimeout(() => nav.set(url.split("?")[1] ?? ""), 250);
      },
    }),
  };
});

vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a>,
}));

vi.mock("@/lib/incidents", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/incidents")>();
  return {
    ...actual,
    useIncidentFilters: () => ({ data: { sites: [], hazard_categories: [], activities: [], incident_types: [] } }),
    useIncidents: () => ({ data: { items: [], total: 0 }, isPending: false, isError: false, isPlaceholderData: false }),
  };
});

beforeEach(() => {
  nav.replaced.length = 0;
});

describe("IncidentsTable URL state", () => {
  it("doesn't bring cleared filters back when the reviewer then searches", async () => {
    nav.set("incident_type=fire&sort=potential_severity&order=desc");
    const user = userEvent.setup();
    render(<IncidentsTable />);

    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    await user.click(screen.getByRole("searchbox", { name: "Search incidents" }));
    await user.paste("IR-0030");

    await waitFor(() => expect(nav.get()).toContain("q=IR-0030"), { timeout: 2000 });
    expect(nav.get()).toBe("q=IR-0030");
  });

  it("keeps the other filters when the search changes, and starts again at page 1", async () => {
    nav.set("incident_type=fire&offset=25");
    const user = userEvent.setup();
    render(<IncidentsTable />);

    await user.click(screen.getByRole("searchbox", { name: "Search incidents" }));
    await user.paste("crane");

    await waitFor(() => expect(nav.get()).toContain("q=crane"), { timeout: 2000 });
    expect(new URLSearchParams(nav.get()).get("incident_type")).toBe("fire");
    expect(nav.get()).not.toContain("offset");
  });
});
