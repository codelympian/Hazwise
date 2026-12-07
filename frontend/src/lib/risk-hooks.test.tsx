import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import type { Matrix, Rule } from "./risk";

// The API returns what was saved; nothing else is mocked.
const api = vi.hoisted(() => ({ GET: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), POST: vi.fn() }));
vi.mock("@/lib/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api/client")>()),
  api,
}));

const { riskKeys, useUpdateMatrix, useUpdateRule } = await import("./risk");

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  return { client, wrapper };
}

const ok = <T,>(data: T) => ({ data, response: new Response(null, { status: 200 }) });

describe("after a save", () => {
  it("shows the saved rule at once, so a second edit sends the new version", async () => {
    const { client, wrapper } = setup();
    client.setQueryData(riskKeys.rule("r1"), { id: "r1", version: 1 } as Rule);
    api.PATCH.mockResolvedValue(ok({ id: "r1", version: 2 }));
    api.GET.mockReturnValue(new Promise(() => {})); // the background refetch never lands
    const { result } = renderHook(() => useUpdateRule("r1"), { wrapper });

    await act(() => result.current.mutateAsync({ expected_version: 1, base_likelihood: 4 }));

    await waitFor(() => expect(client.getQueryData<Rule>(riskKeys.rule("r1"))?.version).toBe(2));
  });

  it("shows the saved matrix at once", async () => {
    const { client, wrapper } = setup();
    client.setQueryData(riskKeys.matrix, { version: 1 } as Matrix);
    api.PUT.mockResolvedValue(ok({ version: 2 }));
    api.GET.mockReturnValue(new Promise(() => {}));
    const { result } = renderHook(() => useUpdateMatrix(), { wrapper });

    await act(() => result.current.mutateAsync({ expected_version: 1, severity: [], likelihood: [], bands: [] }));

    await waitFor(() => expect(client.getQueryData<Matrix>(riskKeys.matrix)?.version).toBe(2));
  });
});
