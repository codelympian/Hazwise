import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ThemeProvider } from "next-themes";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ThemeSwitch } from "./theme-switch";

// jsdom has no matchMedia; next-themes asks it for the system preference (light here).
beforeEach(() => {
  vi.stubGlobal(
    "matchMedia",
    vi.fn((query: string) => ({
      matches: false,
      media: query,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
    })),
  );
  localStorage.clear();
  document.documentElement.className = "";
});

function renderSwitch() {
  return render(
    <ThemeProvider attribute="class" defaultTheme="system" enableSystem>
      <ThemeSwitch />
    </ThemeProvider>,
  );
}

describe("ThemeSwitch", () => {
  it("switches the whole page to dark and remembers the choice", async () => {
    renderSwitch();
    await userEvent.click(screen.getByRole("button", { name: /Theme/ }));
    await userEvent.click(screen.getByRole("menuitemradio", { name: "Dark" }));

    expect(document.documentElement).toHaveClass("dark");
    expect(localStorage.getItem("theme")).toBe("dark");
  });

  it("offers light, dark and the system setting, with the current one checked", async () => {
    renderSwitch();
    await userEvent.click(screen.getByRole("button", { name: /Theme/ }));
    expect(screen.getByRole("menuitemradio", { name: /System/ })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("menuitemradio", { name: "Light" })).toHaveAttribute("aria-checked", "false");

    await userEvent.click(screen.getByRole("menuitemradio", { name: "Light" }));
    expect(document.documentElement).not.toHaveClass("dark");
    expect(localStorage.getItem("theme")).toBe("light");
  });
});
