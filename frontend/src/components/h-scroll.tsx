"use client";

import { type ReactNode, useEffect, useRef, useState } from "react";

import { cn } from "@/lib/utils";

/** What to call the region: an explicit label, the table's caption, or the section heading. */
function nameFor(el: HTMLElement, label?: string): string {
  if (label) return label;
  const caption = el.querySelector("caption")?.textContent?.trim();
  if (caption) return caption;
  const labelledBy = el.closest("section[aria-labelledby]")?.getAttribute("aria-labelledby");
  const heading = labelledBy ? document.getElementById(labelledBy)?.textContent?.trim() : null;
  return heading || "Table";
}

/**
 * A box that scrolls sideways on narrow screens. While its content overflows it
 * becomes a named, focusable region, so keyboard users can scroll it too (WCAG
 * 2.1.1; axe: scrollable-region-focusable). When nothing overflows it adds no Tab stop.
 */
export function HScroll({
  label,
  className,
  children,
  ...rest
}: { label?: string; className?: string; children: ReactNode } & Record<`data-${string}`, string>) {
  const ref = useRef<HTMLDivElement>(null);
  const [name, setName] = useState<string | null>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    // ", scrolls sideways" keeps it apart from its section's own name and says why it takes focus.
    const check = () => setName(el.scrollWidth > el.clientWidth + 1 ? `${nameFor(el, label)}, scrolls sideways` : null);
    const observer = new ResizeObserver(check);
    observer.observe(el);
    if (el.firstElementChild) observer.observe(el.firstElementChild);
    return () => observer.disconnect();
  }, [label]);

  return (
    <div
      ref={ref}
      className={cn(
        "overflow-x-auto rounded-[inherit] outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50",
        className,
      )}
      {...(name ? { tabIndex: 0, role: "region", "aria-label": name } : {})}
      {...rest}
    >
      {children}
    </div>
  );
}
