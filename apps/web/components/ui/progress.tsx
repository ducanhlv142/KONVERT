import { cn } from "@/lib/utils";

export function Progress({ value, className }: { value: number; className?: string }) {
  const pct = Math.round(Math.max(0, Math.min(1, value)) * 100);
  return (
    <div
      role="progressbar"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={pct}
      className={cn("h-2 w-full overflow-hidden rounded-full bg-neutral-200 dark:bg-neutral-800", className)}
    >
      <div className="h-full bg-indigo-600 transition-[width] duration-200" style={{ width: `${pct}%` }} />
    </div>
  );
}
