// StatusChip and PageHead from the old platform (features/shell/components/status.tsx).
import { cn } from "@/lib/utils";

/** ok, warn and bad use the state colours; info uses the accent; idle stays grey. */
export type Tone = "ok" | "warn" | "bad" | "info" | "idle";

// --success and --warning are the state tokens of the design system; grey until they exist.
const DOT: Record<Tone, string> = {
  ok: "bg-[var(--success,var(--muted-foreground))]",
  warn: "bg-[var(--warning,var(--muted-foreground))]",
  bad: "bg-destructive",
  info: "bg-primary",
  idle: "bg-muted-foreground/60",
};

/** A small pill: a coloured dot and a word. The colour only repeats what the word says. */
export function StatusChip({ tone, children, className }: { tone: Tone; children: React.ReactNode; className?: string }) {
  return (
    <span className={cn("inline-flex h-5 w-fit shrink-0 items-center gap-1.5 rounded-full border border-border px-2 text-xs font-medium whitespace-nowrap",
                        tone === "bad" ? "text-destructive" : "text-foreground", className)}>
      <span aria-hidden className={cn("size-1.5 shrink-0 rounded-full", DOT[tone])} />
      {children}
    </span>
  );
}

/** Title, one plain sentence, and the main action on the right. */
export function PageHead({ title, lead, action }: { title: React.ReactNode; lead: React.ReactNode; action?: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3 pt-2">
      <div className="flex min-w-0 flex-col gap-1">
        <h1 className="text-2xl font-semibold tracking-[-0.01em]">{title}</h1>
        <p className="text-sm text-muted-foreground">{lead}</p>
      </div>
      {action && <div className="flex flex-wrap items-center gap-2">{action}</div>}
    </div>
  );
}
