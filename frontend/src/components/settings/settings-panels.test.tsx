import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { SettingsPanels } from "./settings-panels";

vi.mock("@/lib/session", () => ({
  useSession: () => ({
    data: {
      user: { full_name: "Ada Admin", email: "ada@example.com", role: "admin" },
      organization: { name: "Kestrel" },
    },
  }),
  useSystemInfo: () => ({
    data: { llm_provider: "mock", mock_mode: true, embedding_model: "bge-small", app_env: "development" },
    isPending: false,
    isError: false,
  }),
}));

describe("SettingsPanels", () => {
  it("explains mock mode without breaking the definition lists (axe: definition-list)", () => {
    const { container } = render(<SettingsPanels />);
    expect(screen.getByText(/The mock provider returns deterministic placeholder text/)).toBeVisible();

    // A <dl> may hold only dt/dd groups; anything else breaks how screen readers read it.
    const lists = container.querySelectorAll("dl");
    expect(lists).toHaveLength(2);
    for (const dl of lists) {
      for (const child of dl.children) {
        expect(child.tagName).toBe("DIV");
        expect([...child.children].map((el) => el.tagName)).toEqual(["DT", "DD"]);
      }
    }
  });
});
