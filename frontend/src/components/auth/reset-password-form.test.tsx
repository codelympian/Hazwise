import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithQuery } from "@/test/render";

import { ResetPasswordForm } from "./reset-password-form";

const post = vi.fn();
vi.mock("@/lib/api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api/client")>();
  return { ...actual, api: { POST: (...args: unknown[]) => post(...args) } };
});

const NEW = "a-fresh-passphrase";

async function choose(next: string, confirm: string) {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("New password"), next);
  await user.type(screen.getByLabelText("Confirm new password"), confirm);
  await user.click(screen.getByRole("button", { name: "Reset password" }));
}

describe("ResetPasswordForm", () => {
  beforeEach(() => {
    post.mockReset();
    window.location.hash = "#token=tok.en.123";
  });
  afterEach(() => {
    window.location.hash = "";
  });

  it("sends the link's token with the new password, then points to sign in", async () => {
    post.mockResolvedValue({ data: undefined, error: undefined, response: { status: 204, ok: true } });
    renderWithQuery(<ResetPasswordForm />);
    await choose(NEW, NEW);

    expect(post).toHaveBeenCalledWith("/auth/password-reset/confirm", {
      body: { token: "tok.en.123", new_password: NEW },
    });
    expect(await screen.findByRole("status")).toHaveTextContent("Your password has been changed");
    expect(screen.getByText("Password reset")).toHaveFocus();
    expect(screen.getByRole("link", { name: "Sign in with your new password" })).toHaveAttribute("href", "/login");
  });

  it("doesn't send passwords that don't match", async () => {
    renderWithQuery(<ResetPasswordForm />);
    await choose(NEW, "something-else-entirely");

    expect(screen.getByText("The new passwords don't match.")).toBeInTheDocument();
    expect(screen.getByLabelText("Confirm new password")).toHaveAttribute("aria-invalid", "true");
    expect(post).not.toHaveBeenCalled();
  });

  it("offers a new link when this one is used up or expired", async () => {
    post.mockResolvedValue({
      data: undefined,
      error: { detail: "This reset link is invalid or has expired. Ask for a new one." },
      response: { status: 400, ok: false },
    });
    renderWithQuery(<ResetPasswordForm />);
    await choose(NEW, NEW);

    expect(await screen.findByText(/This reset link is invalid or has expired/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ask for a new link" })).toHaveAttribute("href", "/forgot-password");
  });

  it("explains a link without a token instead of showing the form", () => {
    window.location.hash = "";
    renderWithQuery(<ResetPasswordForm />);

    expect(screen.getByText("This reset link is incomplete")).toBeInTheDocument();
    expect(screen.queryByLabelText("New password")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ask for a new link" })).toHaveAttribute("href", "/forgot-password");
  });
});
