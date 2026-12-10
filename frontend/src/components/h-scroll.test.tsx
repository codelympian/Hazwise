import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { HScroll } from "./h-scroll";

// jsdom has no layout: fake the widths and a ResizeObserver that reports at once.
let scrollWidth = 0;
let clientWidth = 0;

beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, "scrollWidth", "get").mockImplementation(() => scrollWidth);
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockImplementation(() => clientWidth);
  globalThis.ResizeObserver = class {
    constructor(private cb: ResizeObserverCallback) {}
    observe() {
      this.cb([], this as unknown as ResizeObserver);
    }
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

afterEach(() => vi.restoreAllMocks());

describe("HScroll", () => {
  it("becomes a named, focusable region when its content is wider than it is", () => {
    scrollWidth = 600;
    clientWidth = 300;
    render(
      <HScroll label="Risk matrix">
        <p>wide content</p>
      </HScroll>,
    );
    const region = screen.getByRole("region", { name: "Risk matrix, scrolls sideways" });
    expect(region).toHaveAttribute("tabindex", "0");
  });

  it("adds no Tab stop when nothing needs scrolling", () => {
    scrollWidth = 300;
    clientWidth = 300;
    render(
      <HScroll label="Risk matrix">
        <p>fits</p>
      </HScroll>,
    );
    expect(screen.queryByRole("region")).not.toBeInTheDocument();
    expect(screen.getByText("fits").parentElement).not.toHaveAttribute("tabindex");
  });

  it("names itself from the nearest section heading when no label is given", () => {
    scrollWidth = 600;
    clientWidth = 300;
    render(
      <section aria-labelledby="h">
        <h2 id="h">Hazards</h2>
        <HScroll>
          <p>wide</p>
        </HScroll>
      </section>,
    );
    expect(screen.getByRole("region", { name: "Hazards, scrolls sideways" })).toHaveAttribute("tabindex", "0");
  });
});
