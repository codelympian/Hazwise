import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/client";

import { LoadError } from "./load-error";

vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a>,
}));

describe("LoadError", () => {
  it("says what failed, announces it, and retries on request", async () => {
    const retry = vi.fn();
    const user = userEvent.setup();
    render(<LoadError what="the risk matrix" error={new Error("boom")} onRetry={retry} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't load the risk matrix.");
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(retry).toHaveBeenCalledOnce();
  });

  it("offers a way back instead of a retry when the thing doesn't exist", () => {
    render(
      <LoadError
        what="this incident"
        error={new ApiError(404, "Not found")}
        onRetry={vi.fn()}
        notFound={{ text: "This incident doesn't exist, or it belongs to another organization.", back: "/incidents", backLabel: "Back to the Incident Library" }}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("This incident doesn't exist");
    expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to the Incident Library" })).toHaveAttribute("href", "/incidents");
  });

  it("still retries other errors on a page that knows about not-found", () => {
    render(
      <LoadError
        what="this incident"
        error={new ApiError(500, "Server error")}
        onRetry={vi.fn()}
        notFound={{ text: "Gone", back: "/incidents", backLabel: "Back" }}
      />,
    );
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });
});
