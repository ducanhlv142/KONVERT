"use client";

import { Download, RotateCcw, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";

import { Lettering } from "@/components/board";
import { Button, buttonVariants } from "@/components/ui/button";
import { downloadUrl, listOutputs, resultUrl, type FileInfo, type Job, type Output } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { lookOf } from "@/lib/look";
import { cn, formatBytes } from "@/lib/utils";

const extensionOf = (name: string) => name.split(".").pop() ?? "";
const SHOWN = 12;

/** The finished job: take the result home, look at it, or go on. */
export function Result({ job, files, onBack, onRemove, onStartOver }: { job: Job; files: FileInfo[]; onBack: () => void; onRemove: () => void; onStartOver: () => void }) {
  const { t } = useI18n();
  const done = job.status === "succeeded";
  const [outputs, setOutputs] = useState<Output[]>(() => job.outputs.map((name) => ({ name, size: 0 })));
  useEffect(() => {
    if (done) listOutputs(job.id).then(setOutputs).catch(() => {}); // the sizes are an extra
  }, [done, job.id]);

  const total = outputs.reduce((sum, o) => sum + o.size, 0);
  const before = files.reduce((sum, f) => sum + f.size, 0);
  const smaller = job.operation_id.endsWith(".compress") && total > 0 && total < before;

  return (
    <div className="grid animate-rise gap-6">
      <div className="flex flex-wrap items-center gap-2">
        {done && (
          <a data-testid="download" className={cn(buttonVariants({ size: "lg" }), "w-full sm:w-auto sm:px-8")} href={downloadUrl(job.id)}>
            <Download className="size-5" aria-hidden />
            {t("download")}
          </a>
        )}
        <Button variant="outline" size="lg" className="grow sm:grow-0" onClick={onBack} data-testid="again">
          <RotateCcw className="size-4" aria-hidden />
          {done ? t("again") : t("retry")}
        </Button>
        {done && (
          <Button variant="outline" size="lg" className="grow sm:grow-0" onClick={onStartOver}>
            {t("startOver")}
          </Button>
        )}
        <Button variant="destructive" size="lg" className="sm:ml-auto" onClick={onRemove}>
          <Trash2 className="size-4" aria-hidden />
          {t("deleteNow")}
        </Button>
      </div>

      {done && outputs.length === 1 && (
        <figure className="grid gap-3">
          <figcaption className="flex flex-wrap items-baseline justify-between gap-x-4">
            <span className="min-w-0 font-medium [overflow-wrap:anywhere]">{outputs[0].name}</span>
            {total > 0 && (
              <span className="text-sm text-muted tabular-nums">
                {smaller && `${formatBytes(before)} → `}
                {formatBytes(total)}
                {smaller && <strong className="ml-2 font-semibold text-ok">−{Math.round((1 - total / before) * 100)}%</strong>}
              </span>
            )}
          </figcaption>
          <Look jobId={job.id} name={outputs[0].name} />
        </figure>
      )}
      {done && outputs.length > 1 && <Many job={job} outputs={outputs} total={total} />}
    </div>
  );
}

function Many({ job, outputs, total }: { job: Job; outputs: Output[]; total: number }) {
  const { t } = useI18n();
  return (
    <section aria-label={t("resultList")} className="grid gap-3">
      <p className="text-muted">
        {outputs.length} {t("resultFiles")}
        {total > 0 && ` (${formatBytes(total)})`}
      </p>
      <ul className="grid grid-cols-2 gap-4 sm:grid-cols-3">
        {outputs.slice(0, SHOWN).map((o) => (
          <li key={o.name} className="min-w-0">
            <a href={downloadUrl(job.id, o.name)} title={o.name} aria-label={`${t("download")}: ${o.name}`} className="group grid gap-2 rounded-lg text-sm">
              <span className="relative grid aspect-[4/3] place-items-center overflow-hidden rounded-lg border border-line bg-raised p-2 transition-colors group-hover:border-accent-ink">
                <Thumb jobId={job.id} name={o.name} />
              </span>
              <span className="flex items-baseline justify-between gap-2">
                <span className="truncate">{o.name.split("/").pop()}</span>
                {o.size > 0 && <span className="shrink-0 text-muted tabular-nums">{formatBytes(o.size)}</span>}
              </span>
            </a>
          </li>
        ))}
      </ul>
      {outputs.length > SHOWN && (
        <p className="text-sm text-muted">
          +{outputs.length - SHOWN} {t("more")}
        </p>
      )}
    </section>
  );
}

const Kind = ({ name }: { name: string }) => <Lettering text={extensionOf(name).toUpperCase().slice(0, 8)} className="h-5 text-muted" />;

function Thumb({ jobId, name }: { jobId: string; name: string }) {
  const [state, setState] = useState<"loading" | "shown" | "none">(lookOf(name) === "picture" ? "loading" : "none");
  return (
    <>
      {state !== "shown" && <Kind name={name} />}
      {state !== "none" && (
        // eslint-disable-next-line @next/next/no-img-element -- a small same-origin PNG from our API
        <img
          src={resultUrl(jobId, name, 320)}
          alt=""
          className={cn("paper max-h-full max-w-full", state === "loading" ? "absolute size-px opacity-0" : "animate-fade")}
          onLoad={() => setState("shown")}
          onError={() => setState("none")}
        />
      )}
    </>
  );
}

/** The result itself, as far as a browser can show it. */
export function Look({ jobId, name }: { jobId: string; name: string }) {
  const { t } = useI18n();
  const kind = lookOf(name);
  const [state, setState] = useState<"loading" | "shown" | "none">(kind ? "loading" : "none");
  const [text, setText] = useState("");
  useEffect(() => {
    if (kind !== "text") return;
    let gone = false;
    fetch(resultUrl(jobId, name))
      .then((r) => (r.ok ? r.text() : Promise.reject(new Error(r.statusText))))
      .then((content) => !gone && (setText(content), setState(content.trim() ? "shown" : "none")))
      .catch(() => !gone && setState("none"));
    return () => void (gone = true);
  }, [kind, jobId, name]);

  const url = resultUrl(jobId, name);
  const failed = () => setState("none");
  if (state === "none") {
    return (
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2 rounded-xl border border-line bg-surface p-5 text-muted" data-testid="look" data-look="none">
        <Kind name={name} />
        <p className="min-w-52 flex-1">{t("noPreview")}</p>
      </div>
    );
  }
  return (
    <div data-testid="look" data-look={state === "shown" ? kind : "loading"} className={cn("relative overflow-hidden rounded-xl border border-line bg-surface", state === "loading" && "min-h-52 bg-raised")}>
      {state === "loading" && (
        <span className="absolute inset-0 grid animate-pulse place-items-center">
          <Kind name={name} />
        </span>
      )}
      {kind === "picture" && (
        // eslint-disable-next-line @next/next/no-img-element -- a same-origin PNG from our API
        <img src={url} alt={name} className={cn("paper mx-auto max-h-[70vh] w-auto max-w-full", state === "loading" ? "opacity-0" : "animate-fade")} onLoad={() => setState("shown")} onError={failed} />
      )}
      {kind === "text" && <pre className="max-h-[60vh] overflow-auto p-4 font-mono text-sm leading-relaxed">{text}</pre>}
      {kind === "video" && <video src={url} controls preload="metadata" className="mx-auto max-h-[70vh] w-full bg-black" onLoadedMetadata={() => setState("shown")} onError={failed} />}
      {kind === "sound" && <audio src={url} controls preload="metadata" className="w-full p-3" onLoadedMetadata={() => setState("shown")} onError={failed} />}
    </div>
  );
}
