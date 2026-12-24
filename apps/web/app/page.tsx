"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { Conversion } from "@/components/conversion";
import { FileDrop } from "@/components/file-drop";
import { FileList, type Pending } from "@/components/file-list";
import { Header } from "@/components/header";
import { History } from "@/components/history";
import { PageGrid } from "@/components/page-grid";
import { SchemaForm, defaultsFor, type Params } from "@/components/schema-form";
import { SignIn } from "@/components/sign-in";
import { ToolPicker } from "@/components/tool-picker";
import {
  TERMINAL,
  applicableOperations,
  createJob,
  deleteFile,
  deleteJob,
  listJobs,
  listOperations,
  uploadFile,
  watchJob,
  type FileInfo,
  type Job,
  type Operation,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { say } from "@/lib/messages";
import { initialPages, type PageItem } from "@/lib/pages";
import { formatParam, isShown, startFormat, targetFrom, toolTitle } from "@/lib/tools";

const ORGANIZE = "pdf.organize";

export default function Home() {
  const { t, lang } = useI18n();
  const { me, problem, mustSignIn } = useAuth();
  const [ops, setOps] = useState<Operation[]>([]);
  const [opId, setOpId] = useState<string | null>(null);
  const [params, setParams] = useState<Params>({});
  const [pages, setPages] = useState<PageItem[]>([]);
  const [files, setFiles] = useState<FileInfo[]>([]);
  const [pending, setPending] = useState<Pending[]>([]);
  const [job, setJob] = useState<Job | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [error, setError] = useState<string | null>(null);
  const unwatch = useRef<(() => void) | null>(null);
  const counter = useRef(0);
  const uploads = useRef(new Map<number, AbortController>());

  useEffect(() => {
    listOperations().then(setOps).catch((e: Error) => setError(e.message));
    return () => unwatch.current?.();
  }, []);

  const loadJobs = useCallback(() => {
    listJobs().then(setJobs).catch(() => {}); // the list is an extra; the page works without it
  }, []);
  const allowedIn = me !== null && !mustSignIn;
  const running = job !== null && !TERMINAL.includes(job.status);
  useEffect(() => {
    if (allowedIn && !running) loadJobs();
  }, [allowedIn, running, loadJobs]);

  // Jobs of another tab, or from before a reload: ask again until they are finished.
  const elsewhere = jobs.some((j) => j.id !== job?.id && !TERMINAL.includes(j.status));
  useEffect(() => {
    if (!elsewhere) return;
    const timer = setInterval(() => !document.hidden && loadJobs(), 3000);
    return () => clearInterval(timer);
  }, [elsewhere, loadJobs]);

  const choose = useCallback((next: Operation | null, query = "") => {
    setOpId(next?.id ?? null);
    const values = next ? defaultsFor(next.params_schema) : {};
    const [key, target] = next ? [formatParam(next), targetFrom(next, query)] : [null, null];
    setParams(key && target ? { ...values, [key]: target } : values);
    setJob(null);
    setError(null);
  }, []);

  const applicable = useMemo(() => applicableOperations(ops, files), [ops, files]);
  const picked = ops.find((o) => o.id === opId) ?? null;
  const op = applicable.find((o) => o.id === opId) ?? null;
  const uploading = pending.length > 0;
  const started = files.length > 0 || uploading;

  // With one tool that fits there is nothing to choose.
  useEffect(() => {
    if (!uploading && opId === null && applicable.length === 1) choose(applicable[0]);
  }, [applicable, opId, uploading, choose]);

  // PNG to PNG is hardly what anyone wants, and Excel cannot become Word: start with what fits.
  const kinds = [...new Set(files.map((f) => f.extension))].sort().join(" ");
  const extensions = useMemo(() => kinds.split(" ").filter(Boolean), [kinds]);
  useEffect(() => {
    const key = op && formatParam(op);
    if (!key || extensions.length === 0) return;
    setParams((p) => {
      const format = startFormat(op, extensions, p[key]);
      return format === null || format === p[key] ? p : { ...p, [key]: format };
    });
  }, [op, extensions]);

  // The organiser starts from the untouched document whenever its file changes.
  const organizeFile = op?.id === ORGANIZE ? files[0] : undefined;
  useEffect(() => {
    if (organizeFile?.pages) setPages(initialPages(organizeFile.pages));
  }, [organizeFile?.file_id, organizeFile?.pages]);

  /** Other files make the shown result an old one. It stays in the list of recent results. */
  const changeFiles = useCallback((next: (files: FileInfo[]) => FileInfo[]) => {
    setJob((j) => (j && TERMINAL.includes(j.status) ? null : j));
    setFiles(next);
  }, []);

  const onFiles = useCallback(
    async (chosen: File[]) => {
      setError(null);
      const batch = chosen.map((file) => ({ id: ++counter.current, file, stop: new AbortController() }));
      for (const { id, stop } of batch) uploads.current.set(id, stop);
      setPending((p) => [...p, ...batch.map(({ id, file }) => ({ id, name: file.name, progress: 0 }))]);
      for (const { id, file, stop } of batch) {
        const show = (progress: number) => setPending((p) => p.map((x) => (x.id === id ? { ...x, progress } : x)));
        try {
          const info = await uploadFile(file, show, stop.signal);
          changeFiles((f) => [...f, info]);
        } catch (e) {
          if (!stop.signal.aborted) setError(`${file.name}: ${say(lang, (e as Error).message)}`);
        } finally {
          uploads.current.delete(id);
          setPending((p) => p.filter((x) => x.id !== id));
        }
      }
    },
    [changeFiles, lang],
  );

  function stopUpload(id: number) {
    uploads.current.get(id)?.abort();
    setPending((p) => p.filter((x) => x.id !== id));
  }

  function removeFiles(ids: string[]) {
    changeFiles((f) => f.filter((x) => !ids.includes(x.file_id)));
    for (const id of ids) deleteFile(id).catch(() => {});
  }

  async function run() {
    if (!op) return;
    setError(null);
    unwatch.current?.();
    try {
      // Options that are not shown keep their defaults: nobody could see or correct them.
      const props = op.params_schema.properties ?? {};
      const shown = Object.entries(params).filter(([key]) => !props[key] || isShown(props[key], params, extensions));
      const body = op.id === ORGANIZE ? { pages } : Object.fromEntries(shown);
      const created = await createJob(op.id, files.map((f) => f.file_id), body);
      setJob(created);
      unwatch.current = watchJob(created.id, setJob, () => setError(t("connLost")));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function removeJob(id: string) {
    if (job?.id === id) {
      unwatch.current?.();
      setJob(null);
    }
    await deleteJob(id).catch(() => {});
    loadJobs();
  }

  function startOver() {
    removeFiles(files.map((f) => f.file_id));
    choose(null);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  /** A tool chosen before any file: the way on is the drop zone at the top. */
  function chooseFirst(next: Operation, query: string) {
    choose(next, query);
    document.getElementById("drop")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  const hasEncrypted = files.some((f) => f.encrypted);
  const notes = [
    ...(op?.per_file && files.length > 1 ? [t("batchHint")] : []),
    ...(hasEncrypted && op && op.id !== "pdf.unlock" ? [t("encrypted")] : []),
  ];

  return (
    <>
      <Header onError={setError} />
      <main className="mx-auto grid w-full max-w-6xl gap-10 px-4 py-8 sm:py-10">
        {problem && !me?.user && (
          <p role="alert" className="animate-rise rounded-xl bg-warn-soft px-4 py-3 text-sm text-warn">
            {t(`login_${problem}`)}
          </p>
        )}

        {mustSignIn ? (
          <SignIn />
        ) : !started ? (
          <>
            <FileDrop
              onFiles={onFiles}
              busy={uploading}
              wanted={picked && { title: toolTitle(picked, lang), formats: picked.inputs, clear: () => choose(null) }}
            />
            <History jobs={jobs} ops={ops} onDelete={removeJob} />
            {ops.length > 0 && <ToolPicker ops={ops} selected={opId} onPick={chooseFirst} heading={t("allTools")} />}
          </>
        ) : (
          <>
            <div className="grid items-start gap-8 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
              <div className="grid gap-4 lg:sticky lg:top-24">
                <FileList files={files} pending={pending} showOrder={!op?.per_file} locked={running} onChange={(next) => changeFiles(() => next)} onRemove={removeFiles} onStop={stopUpload} />
                <FileDrop small onFiles={onFiles} busy={uploading || running} />
              </div>

              <div className="grid min-w-0 gap-4">
                {op ? (
                  <Conversion
                    key={op.id}
                    op={op}
                    files={files}
                    params={params}
                    job={job}
                    notes={notes}
                    blocked={running || uploading}
                    onChangeTool={() => choose(null)}
                    onRun={run}
                    onBack={() => setJob(null)}
                    onRemove={() => job && removeJob(job.id)}
                    onStartOver={startOver}
                  >
                    {organizeFile?.pages && !organizeFile.encrypted ? (
                      <PageGrid fileId={organizeFile.file_id} pageCount={organizeFile.pages} value={pages} onChange={setPages} />
                    ) : (
                      op.id !== ORGANIZE && <SchemaForm schema={op.params_schema} value={params} onChange={setParams} extensions={extensions} />
                    )}
                  </Conversion>
                ) : files.length === 0 ? null : applicable.length > 0 ? (
                  <>
                    {picked && !uploading && <p className="rounded-xl bg-warn-soft px-4 py-3 text-sm text-warn">{t("wrongTool")}</p>}
                    <ToolPicker ops={applicable} selected={opId} onPick={choose} heading={t("suited")} />
                  </>
                ) : (
                  ops.length > 0 && <p className="rounded-xl bg-warn-soft px-4 py-3 text-sm text-warn">{t("noApplicable")}</p>
                )}
              </div>
            </div>
            <History jobs={jobs.filter((j) => j.id !== job?.id)} ops={ops} onDelete={removeJob} />
          </>
        )}

        {error && (
          <p role="alert" className="fixed inset-x-4 bottom-4 z-30 mx-auto flex max-w-xl animate-rise items-start justify-between gap-3 rounded-xl border border-bad/30 bg-bad-soft px-4 py-3 text-sm text-bad shadow-(--shadow)">
            <span className="[overflow-wrap:anywhere]">{say(lang, error)}</span>
            <button type="button" className="shrink-0 cursor-pointer font-semibold underline underline-offset-2" onClick={() => setError(null)}>
              {t("close")}
            </button>
          </p>
        )}
      </main>
    </>
  );
}
