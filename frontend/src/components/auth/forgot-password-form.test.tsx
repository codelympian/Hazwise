import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithQuery } from "@/test/render";

import { ForgotPasswordForm } from "./forgot-password-form";

const post = vi.fn();
vi.mock("@/lib/api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api/client")>();
  return { ...actual, api: { POST: (...args: unknown[]) => post(...args) } };
});

async function ask(email: string) {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Email"), email);
  await user.click(screen.getByRole("button", { name: "Send reset link" }));
  return user;
}

describe("ForgotPasswordForm", () => {
  beforeEach(() => post.mockReset());

  it("sends the email, then says a link was sent only if the account exists", async () => {
    post.mockResolvedValue({ data: undefined, error: undefined, response: { status: 202, ok: true } });
    renderWithQuery(<ForgotPasswordForm />);
    await ask("ada@example.com");

    expect(post).toHaveBeenCalledWith("/auth/password-reset", { body: { email: "ada@example.com" } });
    expect(await screen.findByRole("status")).toHaveTextContent(
      "If an account exists for ada@example.com, we've sent it a link",
    );
    // The form was replaced, so focus moves to the new heading rather than being lost.
    expect(screen.getByText("Check your email")).toHaveFocus();
    expect(screen.getByRole("link", { name: "Back to sign in" })).toHaveAttribute("href", "/login");
  });

  it("can ask again from the confirmation", async () => {
    post.mockResolvedValue({ data: undefined, error: undefined, response: { status: 202, ok: true } });
    renderWithQuery(<ForgotPasswordForm />);
    const user = await ask("ada@example.com");

    await user.click(await screen.findByRole("button", { name: "ask again" }));
    expect(screen.getByRole("button", { name: "Send reset link" })).toBeInTheDocument();
  });

  it("shows the API's message when the email can't be sent", async () => {
    post.mockResolvedValue({
      data: undefined,
      error: { detail: "Couldn't send the email right now. Try again in a minute." },
      response: { status: 503, ok: false },
    });
    renderWithQuery(<ForgotPasswordForm />);
    await ask("ada@example.com");

    expect(await screen.findByText("Couldn't send the email right now. Try again in a minute.")).toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });
});
