"use client";

import { ArrowLeftRight, ShieldCheck, Trash2, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";

import { Board, useRound, type BoardState } from "@/components/board";
import { Button } from "@/components/ui/button";
import { TERMINAL, type FileInfo, type Job, type Operation } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { say } from "@/lib/messages";
import { resultLabel, titleParts } from "@/lib/tools";
import { cn } from "@/lib/utils";

export const boardState = (job: Job | null): BoardState => {
  if (!job) return "idle";
  if (job.status === "succeeded") return "done";
  return TERMINAL.includes(job.status) ? "failed" : "running";
};

function useSeconds(running: boolean): number {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    if (!running) return;
    const start = Date.now();
    setSeconds(0);
    const timer = setInterval(() => setSeconds(Math.floor((Date.now() - start) / 1000)), 1000);
    return () => clearInterval(timer);
  }, [running]);
  return seconds;
}

/** The board above the work: what becomes what, how far it is, and how it ended. */
export function Stage({
  files,
  op,
  params,
  targets,
  job,
  onChangeTool,
  onCancel,
}: {
  files: FileInfo[];
  op: Operation | null;
  params: Record<string, unknown>;
  /** What the files can become, to show before a tool is chosen. */
  targets: string[];
  job: Job | null;
  onChangeTool: () => void;
  onCancel: () => void;
}) {
  const { t, lang } = useI18n();
  const state = boardState(job);
  const seconds = useSeconds(state === "running");
  const next = useRound(targets.length, op !== null, 2400);
  const extensions = [...new Set(files.map((f) => f.extension.toUpperCase()))];
  const from = extensions.length === 1 ? extensions[0] : t("files").toUpperCase();
  const to = op ? resultLabel(op, params, files) : (targets[next] ?? "?").toUpperCase();
  const { name, detail } = op ? titleParts(op, lang) : { name: t("suited"), detail: "" };
  const percent = Math.round((job?.progress ?? 0) * 100);

  return (
    <div data-theme="dark" className="relative bg-hall text-ink">
      <div className="wrap grid items-center gap-x-12 gap-y-6 py-7 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] lg:py-10">
        <div className="@container">
          <Board from={from} to={to} state={state} cells={4} className="[--flap-max:3.5rem] lg:justify-start" />
        </div>
        <div className="grid min-w-0 gap-2" aria-live="polite">
          <h1 className="font-display text-2xl leading-tight font-semibold tracking-tight text-balance sm:text-3xl">{name}</h1>
          {!job && detail && <p className="text-muted">{detail}</p>}
          {!job && op && (
            <Button variant="outline" onClick={onChangeTool} data-testid="change-tool" className="mt-2 justify-self-start">
              <ArrowLeftRight className="size-4" aria-hidden />
              {t("change")}
            </Button>
          )}
          {job && (
            <p className="flex flex-wrap items-baseline gap-x-2">
              <span data-testid="job-status" className={cn("text-lg font-semibold", state === "done" && "text-ok", state === "failed" && "text-bad")}>
                {t(`status_${job.status}`)}
              </span>
              {state === "running" && (
                <span className="text-muted tabular-nums">
                  {job.message && `${say(lang, job.message)}, `}
                  {percent}%{seconds > 1 && `, ${seconds} ${t("seconds")}`}
                </span>
              )}
            </p>
          )}
          {state === "running" && (
            <Button variant="destructive" onClick={onCancel} className="mt-1 -ml-4 justify-self-start">
              <Trash2 className="size-4" aria-hidden />
              {t("cancel")}
            </Button>
          )}
          {state === "failed" && job?.error && <p className="[overflow-wrap:anywhere]">{say(lang, job.error)}</p>}
          {state === "done" && job && <Report job={job} />}
        </div>
      </div>
      {state === "running" && (
        <div role="progressbar" aria-label={t(`status_${job!.status}`)} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent} className="absolute inset-x-0 bottom-0 h-1 overflow-hidden bg-line">
          <span className="absolute inset-y-0 left-0 bg-accent transition-[width] duration-500" style={{ width: `${percent}%` }} />
          {/* Some programs do not tell how far they are: this shows that work goes on. */}
          <span className="absolute inset-y-0 w-1/4 animate-travel bg-linear-to-r from-transparent via-accent-ink to-transparent" />
        </div>
      )}
    </div>
  );
}

/** What the server found when it compared the result with the original. */
function Report({ job }: { job: Job }) {
  const { t, lang } = useI18n();
  const report = job.fidelity;
  if (!report) return null;
  if (report.warnings.length > 0) {
    return (
      <div className="flex gap-3 rounded-lg bg-warn-soft px-4 py-3 text-warn">
        <TriangleAlert className="mt-0.5 size-5 shrink-0" aria-hidden />
        <div className="min-w-0">
          <p className="font-semibold">{t("checkResult")}</p>
          <ul className="mt-1 grid gap-1 [overflow-wrap:anywhere]">
            {report.warnings.map((w, i) => (
              <li key={i}>{say(lang, w)}</li>
            ))}
          </ul>
        </div>
      </div>
    );
  }
  if (Object.keys(report.details).length === 0) return null; // this tool has nothing to compare
  return (
    <p className="flex items-center gap-2 text-muted">
      <ShieldCheck className="size-5 shrink-0 text-ok" aria-hidden />
      {t("allGood")}
    </p>
  );
}
