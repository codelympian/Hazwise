/**
 * The Hazwise mark: two work zones and the overlap between them.
 * Rings use currentColor; the lens is the brand amber (a logo colour, not a risk rating).
 */
export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 64 64" fill="none" aria-hidden className={className}>
      <path
        d="M32 18.14A16 16 0 0 1 32 45.86A16 16 0 0 1 32 18.14Z"
        fill="#f2b705"
      />
      <circle cx="24" cy="32" r="16" stroke="currentColor" strokeWidth={5} />
      <circle cx="40" cy="32" r="16" stroke="currentColor" strokeWidth={5} />
    </svg>
  );
}

export function Brand() {
  return (
    <div className="flex items-center gap-2">
      <span className="flex size-7 items-center justify-center rounded-md bg-primary text-primary-foreground">
        <LogoMark className="size-5" />
      </span>
      <span className="text-sm font-semibold tracking-tight">
        Hazwise
      </span>
    </div>
  );
}
