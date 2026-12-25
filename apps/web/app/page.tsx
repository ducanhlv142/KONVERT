"use client";

import { Play } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { flushSync } from "react-dom";

import { Departures } from "@/components/departures";
import { Facts } from "@/components/facts";
import { FormatDialog, type Asking } from "@/components/format-dialog";
import { FormatWall } from "@/components/formats";
import { FileDrop } from "@/components/file-drop";
import { FileList, type Pending } from "@/components/file-list";
import { Header } from "@/components/header";
import { History } from "@/components/history";
import { PageGrid } from "@/components/page-grid";
import { Result } from "@/components/result";
import { SchemaForm, defaultsFor, type Params } from "@/components/schema-form";
import { SignIn } from "@/components/sign-in";
import { Stage, boardState } from "@/components/stage";
import { Targets } from "@/components/targets";
import { ToolPicker } from "@/components/tool-picker";
import { Button } from "@/components/ui/button";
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
import { formatParam, isShown, readable, resultLabel, sharedTargets, startFormat, targetFrom, toolTitle } from "@/lib/tools";
import { cn } from "@/lib/utils";

const ORGANIZE = "pdf.organize";

export default function Home() {
  const { t, lang } = useI18n();
  const { me, problem, mustSignIn } = useAuth();
  const [ops, setOps] = useState<Operation[]>([]);
  const [opId, setOpId] = useState<string | null>(null);
  const [params, setParams] = useState<Params>({});
  const [source, setSource] = useState(""); // the format a person said they have, before any file
  const [asking, setAsking] = useState<Asking | null>(null);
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

  const choose = useCallback((next: Operation | null, query = "", from = "") => {
    setOpId(next?.id ?? null);
    setSource(from);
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

  const targets = useMemo(() => sharedTargets(applicable, extensions), [applicable, extensions]);
  const targetNames = useMemo(() => [...targets.keys()].slice(0, 12), [targets]);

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
    window.scrollTo({ top: 0, behavior: "smooth" }); // to the board, which shows how far it is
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

  /** The pressed button is gone and the page is shorter: go on at the board, with the keyboard too. */
  function settle(next: Operation | null, query?: string) {
    choose(next, query);
    window.scrollTo({ top: 0 });
    document.getElementById("main")?.focus({ preventScroll: true });
  }

  /** A tool chosen before any file: the way on is the drop zone at the top. */
  function chooseFirst(next: Operation, query: string, from = "") {
    // At once: a closing dialog gives the focus back to the button that opened it, maybe far below.
    flushSync(() => {
      setAsking(null);
      choose(next, query, from);
    });
    document.querySelector<HTMLElement>("#drop button[data-choose]")?.focus({ preventScroll: true });
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  const hasEncrypted = files.some((f) => f.encrypted);
  const plain = op !== null && op.id !== ORGANIZE && Object.keys(op.params_schema.properties ?? {}).length === 0;
  const notes = [
    ...(plain ? [t("noOptions")] : []),
    ...(op?.per_file && files.length > 1 ? [t("batchHint")] : []),
    ...(hasEncrypted && op && op.id !== "pdf.unlock" ? [t("encrypted")] : []),
  ];

  const formats = useMemo(() => readable(ops), [ops]);
  const state = boardState(job);

  return (
    <>
      <Header onError={setError} />
      <main id="main" tabIndex={-1} className="outline-none">
        {problem && !me?.user && (
          <p role="alert" className="bg-warn-soft py-3 text-warn">
            <span className="wrap block">{t(`login_${problem}`)}</span>
          </p>
        )}

        {mustSignIn ? (
          <SignIn />
        ) : !started ? (
          <>
            <div data-theme="dark" className="bg-hall text-ink">
              <div className="wrap grid grid-cols-[minmax(0,1fr)] items-center gap-x-14 gap-y-10 pt-8 pb-10 lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)] lg:py-11">
                <div className="grid gap-8">
                  <div className="grid gap-4">
                    <h1 className="font-display text-[clamp(2.125rem,4.6vw,3.5rem)] leading-[1.12] font-semibold tracking-tight text-balance">{t("headline")}</h1>
                    <p className="max-w-lg text-lg text-pretty text-muted">{t("tagline", formats.length || "").replace("  ", " ")}</p>
                  </div>
                  <FileDrop
                    onFiles={onFiles}
                    busy={uploading}
                    wanted={picked && { title: toolTitle(picked, lang), formats: picked.inputs, clear: () => choose(null), source }}
                  />
                </div>
                <Departures ops={ops} picked={picked} source={source} params={params} onAsk={(from) => setAsking({ from })} onRoute={(next, from, to) => choose(next, to, from)} />
              </div>
            </div>
            <div className="wrap grid grid-cols-[minmax(0,1fr)] gap-14 py-10">
              <History jobs={jobs} ops={ops} onDelete={removeJob} />
              {ops.length > 0 && (
                <>
                  <FormatWall formats={formats} onPick={(from) => setAsking({ from })} />
                  <ToolPicker ops={ops} selected={opId} onPick={chooseFirst} heading={t("allTools")} about={`${ops.filter((o) => o.group !== "debug").length} ${t("toolCount")}`} />
                </>
              )}
              <Facts />
            </div>
            <FormatDialog
              ops={ops}
              asking={asking}
              chosen={{ from: source, to: picked && source ? resultLabel(picked, params, [{ extension: source }]).toLowerCase() : "" }}
              onAsk={setAsking}
              onRoute={(next, from, to) => chooseFirst(next, to, from)}
              onTool={(next, from) => chooseFirst(next, "", from)}
              onClose={() => setAsking(null)}
            />
          </>
        ) : (
          <>
            <Stage files={files} op={op} params={params} targets={targetNames} job={job} onChangeTool={() => settle(null)} onCancel={() => job && removeJob(job.id)} />
            <div className="wrap grid grid-cols-[minmax(0,1fr)] gap-14 py-8 lg:py-12">
              <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-x-12 gap-y-8 lg:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
                <div className="grid gap-3 lg:sticky lg:top-24">
                  <FileList files={files} pending={pending} showOrder={!op?.per_file} locked={running} onChange={(next) => changeFiles(() => next)} onRemove={removeFiles} onStop={stopUpload} />
                  <FileDrop small onFiles={onFiles} busy={uploading || running} />
                </div>

                {/* On phones a result comes before the files it was made from. */}
                <div className={cn("min-w-0", job && state !== "running" && "max-lg:order-first")}>
                  {op && job && state !== "running" ? (
                    <Result key={job.id} job={job} files={files} onBack={() => setJob(null)} onRemove={() => removeJob(job.id)} onStartOver={startOver} />
                  ) : op ? (
                    <form
                      key={op.id}
                      // While it runs the choices stay in sight, but nothing can be changed.
                      inert={running}
                      className="grid animate-rise gap-7 transition-opacity duration-300 inert:opacity-45"
                      onSubmit={(e) => {
                        e.preventDefault();
                        run();
                      }}
                    >
                      {organizeFile?.pages && !organizeFile.encrypted ? (
                        <PageGrid fileId={organizeFile.file_id} pageCount={organizeFile.pages} value={pages} onChange={setPages} />
                      ) : (
                        op.id !== ORGANIZE && <SchemaForm schema={op.params_schema} value={params} onChange={setParams} extensions={extensions} />
                      )}
                      {notes.map((note) => (
                        <p key={note} className="text-muted">
                          {note}
                        </p>
                      ))}
                      <Button type="submit" size="lg" disabled={running || uploading} className="w-full sm:w-auto sm:justify-self-start sm:px-12">
                        <Play className="size-4.5" aria-hidden />
                        {t("run")}
                      </Button>
                    </form>
                  ) : files.length === 0 ? null : applicable.length > 0 ? (
                    <div className="grid animate-rise gap-10">
                      {picked && !uploading && <p className="rounded-lg bg-warn-soft px-4 py-3 text-warn">{t("wrongTool")}</p>}
                      {targets.size > 0 && <Targets targets={targets} from={extensions[0] ?? ""} onPick={settle} />}
                      <ToolPicker small ops={applicable} selected={opId} onPick={settle} heading={t(targets.size > 0 ? "orTool" : "allTools")} />
                    </div>
                  ) : (
                    ops.length > 0 && <p className="rounded-lg bg-warn-soft px-4 py-3 text-warn">{t("noApplicable")}</p>
                  )}
                </div>
              </div>
              <History jobs={jobs.filter((j) => j.id !== job?.id)} ops={ops} onDelete={removeJob} />
            </div>
          </>
        )}

        {error && (
          <p role="alert" className="fixed inset-x-4 bottom-4 z-30 mx-auto flex max-w-xl animate-rise items-start justify-between gap-3 rounded-lg border border-bad/30 bg-bad-soft px-4 py-3 text-bad shadow-xl">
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
