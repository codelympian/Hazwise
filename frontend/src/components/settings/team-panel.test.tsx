import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Member } from "@/lib/team";
import { renderWithQuery } from "@/test/render";

// Only the network edge is faked: the panel, its hooks and React Query are real.
const api = vi.hoisted(() => ({ GET: vi.fn(), POST: vi.fn() }));
vi.mock("@/lib/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api/client")>()),
  api,
}));

const session = vi.hoisted(() => ({ role: "admin" as "admin" | "reviewer" | "engineer" }));
vi.mock("@/lib/session", () => ({
  useSession: () => ({
    data: {
      user: { id: "u-admin", full_name: "Daniel", email: "daniel@example.com", role: session.role },
      organization: { name: "Spencer's Energy" },
    },
  }),
}));

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const { TeamPanel } = await import("./team-panel");

const respond = <T,>(status: number, body: T) => ({
  ...(status < 400 ? { data: body } : { error: body }),
  response: new Response(null, { status }),
});

const MEMBERS: Member[] = [
  { id: "u-eng", full_name: "Zainab Bello", email: "zainab@example.com", role: "engineer", is_active: true },
  { id: "u-admin", full_name: "Daniel", email: "daniel@example.com", role: "admin", is_active: true },
  { id: "u-rev", full_name: "Kemi Ade", email: "kemi@example.com", role: "reviewer", is_active: true },
];

beforeEach(() => {
  session.role = "admin";
  api.GET.mockReset().mockResolvedValue(respond(200, MEMBERS));
  api.POST.mockReset();
});

async function openForm() {
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Add member" }));
  return user;
}

async function fillForm(user: ReturnType<typeof userEvent.setup>, role: string) {
  await user.type(screen.getByLabelText("Full name"), "Ada Okafor");
  await user.type(screen.getByLabelText("Email"), "ada@example.com");
  await user.type(screen.getByLabelText("Temporary password"), "Welcome!2026x");
  await user.selectOptions(screen.getByLabelText("Role"), role);
}

describe("TeamPanel", () => {
  it.each(["reviewer", "engineer"] as const)("is hidden from a %s and never asks for the member list", (role) => {
    session.role = role;
    const { container } = renderWithQuery(<TeamPanel />);
    expect(container).toBeEmptyDOMElement();
    expect(api.GET).not.toHaveBeenCalled();
  });

  it("lists the organization's members, admins first, and marks the signed-in admin", async () => {
    renderWithQuery(<TeamPanel />);
    const table = await screen.findByRole("table", { name: "Members of Spencer's Energy" });
    const rows = within(table).getAllByRole("row").slice(1); // skip the header row
    expect(rows.map((row) => within(row).getAllByRole("cell")[0].textContent)).toEqual([
      "Daniel (you)",
      "Kemi Ade",
      "Zainab Bello",
    ]);
  });

  it("adds a member with the chosen role and shows them in the list", async () => {
    const added: Member = { id: "u-new", full_name: "Ada Okafor", email: "ada@example.com", role: "reviewer", is_active: true };
    // Like the real server: once the member is saved, the list includes them.
    api.POST.mockImplementation(async () => {
      api.GET.mockResolvedValue(respond(200, [...MEMBERS, added]));
      return respond(201, added);
    });
    renderWithQuery(<TeamPanel />);
    const user = await openForm();

    await fillForm(user, "reviewer");
    await user.click(screen.getByRole("button", { name: "Add to team" }));

    expect(api.POST).toHaveBeenCalledWith("/users", {
      body: { full_name: "Ada Okafor", email: "ada@example.com", password: "Welcome!2026x", role: "reviewer" },
    });
    const table = screen.getByRole("table", { name: "Members of Spencer's Energy" });
    await waitFor(() => expect(within(table).getByText("Ada Okafor")).toBeVisible());
    expect(screen.queryByLabelText("Full name")).not.toBeInTheDocument(); // the form closes
  });

  it("keeps the form and its values when the email is already registered", async () => {
    api.POST.mockResolvedValue(respond(409, { detail: "Email already registered" }));
    renderWithQuery(<TeamPanel />);
    const user = await openForm();

    await fillForm(user, "engineer");
    await user.click(screen.getByRole("button", { name: "Add to team" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Email already registered");
    expect(screen.getByLabelText("Email")).toHaveValue("ada@example.com");
  });

  it("explains what the chosen role can do", async () => {
    renderWithQuery(<TeamPanel />);
    const user = await openForm();
    await user.selectOptions(screen.getByLabelText("Role"), "reviewer");
    expect(screen.getByLabelText("Role")).toHaveAccessibleDescription(/review/i);
  });
});
