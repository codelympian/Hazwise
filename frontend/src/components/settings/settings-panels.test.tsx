import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SettingsPanels } from "./settings-panels";

const session = vi.hoisted(() => ({ role: "admin", show: false }));
const setTechnical = vi.hoisted(() => vi.fn());

vi.mock("@/lib/session", () => ({
  useSession: () => ({
    data: {
      user: {
        full_name: "Ada Admin",
        email: "ada@example.com",
        role: session.role,
      },
      organization: { name: "Kestrel" },
      show_technical_details: session.show,
    },
  }),
  useAiSettings: () => ({
    data: { llm_provider: "mock", embedding_model: "bge-small", app_env: "development" },
    isPending: false,
    isError: false,
  }),
  useSetTechnicalDetails: () => ({ mutate: setTechnical, isPending: false }),
}));

beforeEach(() => {
  session.role = "admin";
  session.show = false;
  setTechnical.mockReset();
});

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

  it("tells admins they always see technical details, with no switch", () => {
    render(<SettingsPanels />);
    expect(screen.getByText("As an admin, you always see technical details.")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).toBeNull();
  });

  it("shows non-admins no AI section, and a switch for technical details (ADR-090)", async () => {
    session.role = "engineer";
    render(<SettingsPanels />);
    expect(screen.queryByText("AI provider")).toBeNull();
    expect(screen.queryByText(/LLM provider|Embedding model/)).toBeNull();

    const toggle = screen.getByRole("checkbox", { name: "Show technical details" });
    expect(toggle).not.toBeChecked();
    await userEvent.click(toggle);
    expect(setTechnical).toHaveBeenCalledWith(true, expect.anything());
  });
});
