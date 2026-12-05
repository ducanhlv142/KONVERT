"use client";

import { Download, Trash2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { FileDrop } from "@/components/file-drop";
import { SchemaForm, defaultsFor, type Params } from "@/components/schema-form";
import { Button, buttonVariants } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import {
  TERMINAL,
  createJob,
  deleteJob,
  downloadUrl,
  listOperations,
  uploadFile,
  watchJob,
  type FileInfo,
  type Job,
  type Operation,
} from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { cn, formatBytes } from "@/lib/utils";

type Pending = { name: string; progress: number; error?: string };

export default function Home() {
  const { t, lang, setLang } = useI18n();
  const [ops, setOps] = useState<Operation[]>([]);
  const [opId, setOpId] = useState("");
  const [params, setParams] = useState<Params>({});
  const [files, setFiles] = useState<FileInfo[]>([]);
  const [pending, setPending] = useState<Pending[]>([]);
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState<string | null>(null);
  const unwatch = useRef<(() => void) | null>(null);

  useEffect(() => {
    listOperations()
      .then((list) => {
        setOps(list);
        if (list[0]) {
          setOpId(list[0].id);
          setParams(defaultsFor(list[0].params_schema));
        }
      })
      .catch((e: Error) => setError(e.message));
    return () => unwatch.current?.();
  }, []);

  const op = useMemo(() => ops.find((o) => o.id === opId), [ops, opId]);

  const onFiles = useCallback(async (picked: File[]) => {
    setError(null);
    for (const file of picked) {
      setPending((p) => [...p, { name: file.name, progress: 0 }]);
      try {
        const info = await uploadFile(file, (fraction) =>
          setPending((p) => p.map((x) => (x.name === file.name ? { ...x, progress: fraction } : x))),
        );
        setFiles((f) => [...f, info]);
      } catch (e) {
        setError((e as Error).message);
      } finally {
        setPending((p) => p.filter((x) => x.name !== file.name));
      }
    }
  }, []);

  async function run() {
    if (!op) return;
    setError(null);
    unwatch.current?.();
    try {
      const created = await createJob(op.id, files.map((f) => f.file_id), params);
      setJob(created);
      unwatch.current = watchJob(created.id, setJob, () => setError(t("connLost")));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function removeJob() {
    if (!job) return;
    unwatch.current?.();
    await deleteJob(job.id).catch(() => {});
    setJob(null);
  }

  const active = job !== null && !TERMINAL.includes(job.status);

  return (
    <main className="mx-auto grid max-w-3xl gap-6 px-4 py-10">
      <header className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">KONVERT</h1>
          <p className="text-neutral-600 dark:text-neutral-400">{t("tagline")}</p>
        </div>
        <Button variant="outline" size="sm" onClick={() => setLang(lang === "vi" ? "en" : "vi")} aria-label="Language">
          {lang === "vi" ? "EN" : "VI"}
        </Button>
      </header>

      <FileDrop onFiles={onFiles} busy={pending.length > 0} />

      {(pending.length > 0 || files.length > 0) && (
        <section aria-label={t("files")} className="grid gap-2">
          {pending.map((p) => (
            <div key={p.name} className="grid gap-1 text-sm">
              <span>
                {t("uploading")}: {p.name}
              </span>
              <Progress value={p.progress} />
            </div>
          ))}
          {files.map((f) => (
            <div key={f.file_id} className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-neutral-200 px-3 py-2 text-sm dark:border-neutral-800">
              <span className="font-medium">{f.name}</span>
              <span className="text-neutral-500">
                {f.extension.toUpperCase()} · {formatBytes(f.size)}
                {f.extension_mismatch && <span className="ml-2 text-amber-600">⚠ {t("mismatch")}</span>}
              </span>
            </div>
          ))}
        </section>
      )}

      {ops.length === 0 && !error && <p className="text-sm text-neutral-500">{t("noOps")}</p>}

      {op && files.length > 0 && (
        <section className="grid gap-4 rounded-xl border border-neutral-200 p-4 dark:border-neutral-800">
          <label className="grid gap-1 text-sm">
            <span className="text-neutral-600 dark:text-neutral-400">{t("operation")}</span>
            <select
              className="h-9 rounded-md border border-neutral-300 bg-transparent px-2 dark:border-neutral-700"
              value={opId}
              onChange={(e) => {
                setOpId(e.target.value);
                const next = ops.find((o) => o.id === e.target.value);
                if (next) setParams(defaultsFor(next.params_schema));
              }}
            >
              {ops.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.title}
                </option>
              ))}
            </select>
          </label>
          <SchemaForm schema={op.params_schema} value={params} onChange={setParams} />
          <div>
            <Button onClick={run} disabled={active}>
              {t("run")}
            </Button>
          </div>
        </section>
      )}

      {job && (
        <section className="grid gap-3 rounded-xl border border-neutral-200 p-4 dark:border-neutral-800" aria-live="polite">
          <div className="flex items-center justify-between text-sm">
            <span data-testid="job-status" className="font-medium">
              {t(`status_${job.status}` as const)}
              {job.message && job.status === "running" ? ` · ${job.message}` : ""}
            </span>
            <span className="text-neutral-500">{Math.round(job.progress * 100)}%</span>
          </div>
          <Progress value={job.progress} />
          {job.error && <p className="text-sm text-red-600">{job.error}</p>}
          <div className="flex flex-wrap gap-2">
            {job.status === "succeeded" && (
              <a data-testid="download" className={cn(buttonVariants())} href={downloadUrl(job.id)}>
                <Download className="size-4" aria-hidden />
                {t("download")}
              </a>
            )}
            <Button variant="destructive" onClick={removeJob}>
              <Trash2 className="size-4" aria-hidden />
              {active ? t("cancel") : t("deleteNow")}
            </Button>
          </div>
        </section>
      )}

      {error && (
        <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {error}
        </p>
      )}
    </main>
  );
}
