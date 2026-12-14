import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithQuery } from "@/test/render";

// Only the network edge is faked: the card, useChangePassword and the CSRF store are real.
const api = vi.hoisted(() => ({ GET: vi.fn(), POST: vi.fn() }));
vi.mock("@/lib/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api/client")>()),
  api,
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const { getCsrfToken, setCsrfToken } = await import("@/lib/api/client");
const { ChangePasswordCard } = await import("./change-password-card");

const respond = <T,>(status: number, body: T) => ({
  ...(status < 400 ? { data: body } : { error: body }),
  response: new Response(null, { status }),
});

const SESSION = {
  user: { id: "u1", full_name: "Zainab", email: "zainab@example.com", role: "engineer", is_active: true },
  organization: { id: "o1", name: "Spencer's Energy", slug: "spencers-energy" },
  csrf_token: "csrf-after-change",
};

beforeEach(() => {
  api.GET.mockReset().mockResolvedValue(respond(200, { ...SESSION, csrf_token: "csrf-before-change" }));
  api.POST.mockReset();
  vi.mocked(toast.success).mockReset();
  setCsrfToken("csrf-before-change");
});

async function fill(current: string, next: string, confirm: string) {
  const user = userEvent.setup();
  renderWithQuery(<ChangePasswordCard />);
  await user.type(screen.getByLabelText("Current password"), current);
  await user.type(screen.getByLabelText("New password"), next);
  await user.type(screen.getByLabelText("Confirm new password"), confirm);
  await user.click(screen.getByRole("button", { name: "Change password" }));
}

describe("ChangePasswordCard", () => {
  it("changes the password, keeps the new CSRF token and clears the form", async () => {
    api.POST.mockResolvedValue(respond(200, SESSION));

    await fill("temporary-pass-1", "my-own-passphrase", "my-own-passphrase");

    expect(api.POST).toHaveBeenCalledWith("/auth/password", {
      body: { current_password: "temporary-pass-1", new_password: "my-own-passphrase" },
    });
    await vi.waitFor(() => expect(toast.success).toHaveBeenCalled());
    // Without the new token, the next save on any page would fail with 403.
    expect(getCsrfToken()).toBe("csrf-after-change");
    expect(screen.getByLabelText("Current password")).toHaveValue("");
    expect(screen.getByLabelText("New password")).toHaveValue("");
  });

  it("doesn't send anything when the two new passwords differ", async () => {
    await fill("temporary-pass-1", "my-own-passphrase", "my-own-passphrasf");

    expect(api.POST).not.toHaveBeenCalled();
    const confirm = screen.getByLabelText("Confirm new password");
    expect(confirm).toHaveAttribute("aria-invalid", "true");
    expect(confirm).toHaveAccessibleDescription(/don't match/);
  });

  it("shows the server's reason and keeps what was typed", async () => {
    api.POST.mockResolvedValue(respond(400, { detail: "Current password is incorrect" }));

    await fill("wrong-password-1", "my-own-passphrase", "my-own-passphrase");

    expect(await screen.findByRole("alert")).toHaveTextContent("Current password is incorrect");
    expect(screen.getByLabelText("New password")).toHaveValue("my-own-passphrase");
    expect(getCsrfToken()).toBe("csrf-before-change");
  });
});
