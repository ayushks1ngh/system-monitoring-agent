import { CircleCheck, CircleX, Info, OctagonAlert, TriangleAlert } from "lucide-react";
import { cn } from "@/lib/utils";

const TONES = {
  good: { icon: CircleCheck, className: "text-success" },
  warn: { icon: TriangleAlert, className: "text-warning" },
  bad: { icon: OctagonAlert, className: "text-destructive" },
  off: { icon: CircleX, className: "text-destructive" },
  info: { icon: Info, className: "text-muted-foreground" },
};

const TONE_OF: Record<string, keyof typeof TONES> = {
  healthy: "good", success: "good", approved: "good",
  warning: "warn", degraded: "warn", pending_approval: "warn", rate_limited: "warn",
  critical: "bad", failed: "bad", error: "bad", blocked: "bad",
  unreachable: "off",
};

/** Icon, colour and text together, so the state never depends on colour alone. */
export function Status({ value, className }: { value: string; className?: string }) {
  const tone = TONES[TONE_OF[value] ?? "info"];
  const Icon = tone.icon;
  return (
    <span className={cn("inline-flex shrink-0 items-center gap-1.5 text-sm font-medium", tone.className, className)}>
      <Icon className="size-4 shrink-0" aria-hidden />
      <span className="capitalize">{value.replaceAll("_", " ")}</span>
    </span>
  );
}
