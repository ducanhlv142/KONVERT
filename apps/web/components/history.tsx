"use client";

import { AlertTriangle, CheckCircle2, Clock, Download, Loader2, Trash2, XCircle } from "lucide-react";
import { useEffect, useState } from "react";

import { ToolIcon } from "@/components/tool-picker";
import { Button, buttonVariants } from "@/components/ui/button";
import { downloadUrl, type Job, type Operation } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { say } from "@/lib/messages";
import { minutesLeft, toolTitle } from "@/lib/tools";
import { cn } from "@/lib/utils";

const STATUS = {
  queued: [Clock, "text-muted"],
  running: [Loader2, "text-accent-ink [&_svg]:animate-spin"],
  succeeded: [CheckCircle2, "text-ok"],
  failed: [XCircle, "text-bad"],
  cancelled: [XCircle, "text-muted"],
  expired: [Clock, "text-muted"],
} as const;

/** The person's own recent results, until they are deleted. */
export function History({ jobs, ops, onDelete }: { jobs: Job[]; ops: Operation[]; onDelete: (id: string) => void }) {
  const { t, lang } = useI18n();
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(timer);
  }, []);

  const alive = jobs.filter((j) => j.status !== "expired" && j.status !== "cancelled" && minutesLeft(j.expires_at, now) > 0);
  if (alive.length === 0) return null;
  return (
    <section aria-label={t("history")} data-testid="history" className="grid gap-3">
      <div>
        <h2 className="font-display text-xl font-semibold tracking-tight">{t("history")}</h2>
        <p className="text-sm text-muted">{t("historyWhy")}</p>
      </div>
      <ul className="overflow-hidden rounded-2xl border border-line bg-surface">
        {alive.map((job) => {
          const op = ops.find((o) => o.id === job.operation_id);
          const [Icon, tone] = STATUS[job.status];
          const names = job.outputs.map((o) => o.split("/").pop() ?? o);
          return (
            <li key={job.id} className="flex animate-rise flex-wrap items-center gap-3 border-line p-3 not-last:border-b">
              <ToolIcon op={op ?? { id: job.operation_id, group: job.operation_id.split(".")[0] }} />
              <div className="min-w-0 flex-1 basis-48">
                <p className="truncate text-sm font-medium" title={names.join("\n")}>
                  {names[0] ?? (op ? toolTitle(op, lang) : job.operation_id)}
                  {names.length > 1 && <span className="font-normal text-muted"> +{names.length - 1}</span>}
                </p>
                <p className="truncate text-xs text-muted">
                  {job.error ? say(lang, job.error) : op ? toolTitle(op, lang) : job.operation_id} · {t("deletedIn")} {minutesLeft(job.expires_at, now)} {t("minutes")}
                </p>
              </div>
              <span className={cn("inline-flex items-center gap-1.5 text-xs font-medium", tone)}>
                <Icon className="size-4" aria-hidden />
                {t(`status_${job.status}`)}
                {job.status === "succeeded" && job.fidelity && !job.fidelity.ok && (
                  <span title={job.fidelity.warnings.map((w) => say(lang, w)).join("\n")}>
                    <AlertTriangle className="size-4 text-warn" aria-label={t("checkResult")} />
                  </span>
                )}
              </span>
              <span className="flex gap-1">
                {job.status === "succeeded" && (
                  <a href={downloadUrl(job.id)} className={cn(buttonVariants({ variant: "outline", size: "icon" }))} aria-label={`${t("download")}: ${names[0] ?? ""}`}>
                    <Download className="size-4" aria-hidden />
                  </a>
                )}
                <Button variant="destructive" size="icon" aria-label={t("deleteNow")} onClick={() => onDelete(job.id)}>
                  <Trash2 className="size-4" aria-hidden />
                </Button>
              </span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
