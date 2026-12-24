"use client";

import { ArrowLeftRight, Download, Play, RotateCcw, ShieldCheck, Trash2, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";

import { Board, type BoardState } from "@/components/board";
import { ToolIcon } from "@/components/tool-picker";
import { Button, buttonVariants } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { TERMINAL, downloadUrl, type FileInfo, type Job, type Operation } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { say } from "@/lib/messages";
import { resultLabel, toolTitle } from "@/lib/tools";
import { cn } from "@/lib/utils";

const boardState = (job: Job | null): BoardState => {
  if (!job) return "idle";
  if (job.status === "succeeded") return "done";
  return TERMINAL.includes(job.status) ? "failed" : "running";
};

/** One conversion from its options over its progress to its result. The options are the children. */
export function Conversion({
  op,
  files,
  params,
  job,
  notes,
  blocked,
  children,
  onChangeTool,
  onRun,
  onBack,
  onRemove,
  onStartOver,
}: {
  op: Operation;
  files: FileInfo[];
  params: Record<string, unknown>;
  job: Job | null;
  notes: string[];
  blocked: boolean;
  children: ReactNode;
  onChangeTool: () => void;
  onRun: () => void;
  onBack: () => void;
  onRemove: () => void;
  onStartOver: () => void;
}) {
  const { t, lang } = useI18n();
  const state = boardState(job);
  const extensions = [...new Set(files.map((f) => f.extension.toUpperCase()))];
  const from = extensions.length === 1 ? extensions[0] : t("files").toUpperCase();

  return (
    <section aria-label={toolTitle(op, lang)} className="animate-rise overflow-hidden rounded-3xl border border-line bg-surface shadow-(--shadow)">
      <div className="flex items-center gap-3 p-4 sm:px-6">
        <ToolIcon op={op} />
        <h2 className="min-w-0 flex-1 font-display text-lg leading-tight font-semibold tracking-tight">{toolTitle(op, lang)}</h2>
        {!job && (
          <Button variant="outline" size="sm" onClick={onChangeTool} data-testid="change-tool">
            <ArrowLeftRight className="size-4" aria-hidden />
            {t("change")}
          </Button>
        )}
      </div>

      <div className="border-y border-line bg-raised px-3 py-6">
        <Board from={from} to={resultLabel(op, params, files)} state={state} size="sm" />
      </div>

      {!job ? (
        <form
          className="grid gap-5 p-4 sm:p-6"
          onSubmit={(e) => {
            e.preventDefault();
            onRun();
          }}
        >
          {children}
          {notes.map((note) => (
            <p key={note} className="text-sm text-muted">
              {note}
            </p>
          ))}
          <Button type="submit" size="lg" disabled={blocked} className="w-full sm:w-auto sm:justify-self-start sm:px-10">
            <Play className="size-4.5" aria-hidden />
            {t("run")}
          </Button>
        </form>
      ) : (
        <div className="grid gap-4 p-4 sm:p-6" aria-live="polite">
          <div className="flex items-center justify-between gap-3 text-sm">
            <span
              data-testid="job-status"
              className={cn("text-base font-semibold", state === "done" && "text-ok", state === "failed" && "text-bad")}
            >
              {t(`status_${job.status}`)}
              {job.message && job.status === "running" && <span className="font-normal text-muted"> · {say(lang, job.message)}</span>}
            </span>
            {state === "running" && <span className="text-muted tabular-nums">{Math.round(job.progress * 100)}%</span>}
          </div>
          {state === "running" && <Progress value={job.progress} label={t(`status_${job.status}`)} />}
          {job.error && <p className="rounded-xl bg-bad-soft px-4 py-3 text-sm text-bad">{say(lang, job.error)}</p>}

          {state === "done" && <Report job={job} />}
          {state === "done" && job.outputs.length > 1 && (
            <p className="text-sm text-muted">
              {job.outputs.length} {t("resultFiles")}
            </p>
          )}

          <div className="flex flex-wrap items-center gap-2">
            {state === "done" && (
              <a data-testid="download" className={cn(buttonVariants({ size: "lg" }), "w-full animate-pop sm:w-auto sm:px-8")} href={downloadUrl(job.id)}>
                <Download className="size-5" aria-hidden />
                {t("download")}
              </a>
            )}
            {state !== "running" && (
              <Button variant="outline" onClick={onBack} data-testid="again">
                <RotateCcw className="size-4" aria-hidden />
                {state === "done" ? t("again") : t("retry")}
              </Button>
            )}
            {state === "done" && (
              <Button variant="ghost" onClick={onStartOver}>
                {t("startOver")}
              </Button>
            )}
            <Button variant="destructive" onClick={onRemove}>
              <Trash2 className="size-4" aria-hidden />
              {state === "running" ? t("cancel") : t("deleteNow")}
            </Button>
          </div>
        </div>
      )}
    </section>
  );
}

/** What the server found when it compared the result with the original. */
function Report({ job }: { job: Job }) {
  const { t, lang } = useI18n();
  const report = job.fidelity;
  if (!report) return null;
  if (report.warnings.length > 0) {
    return (
      <div className="flex gap-3 rounded-xl bg-warn-soft px-4 py-3 text-sm text-warn">
        <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
        <div>
          <p className="font-semibold">{t("checkResult")}</p>
          <ul className="mt-1 grid gap-1">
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
    <p className="flex items-center gap-2 text-sm text-muted">
      <ShieldCheck className="size-4 text-ok" aria-hidden />
      {t("allGood")}
    </p>
  );
}
