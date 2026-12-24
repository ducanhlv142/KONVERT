import { cn } from "@/lib/utils";

export function Progress({ value, className, label }: { value: number; className?: string; label?: string }) {
  const pct = Math.round(Math.max(0, Math.min(1, value)) * 100);
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={pct}
      className={cn("h-2 w-full overflow-hidden rounded-full bg-raised", className)}
    >
      <div className="relative h-full overflow-hidden rounded-full bg-accent transition-[width] duration-300" style={{ width: `${pct}%` }}>
        {pct < 100 && <span className="absolute inset-y-0 w-1/3 animate-travel bg-linear-to-r from-transparent via-white/50 to-transparent" />}
      </div>
    </div>
  );
}
