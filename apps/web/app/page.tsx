"use client";

import { ArrowDown, ArrowUp, Download, Trash2, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { FileDrop } from "@/components/file-drop";
import { GoogleButton } from "@/components/google-button";
import { PageGrid } from "@/components/page-grid";
import { SchemaForm, defaultsFor, type Params } from "@/components/schema-form";
import { Button, buttonVariants } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import {
  TERMINAL,
  applicableOperations,
  createJob,
  deleteFile,
  deleteJob,
  downloadUrl,
  listOperations,
  uploadFile,
  watchJob,
  type FileInfo,
  type Job,
  type Operation,
  previewUrl,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { initialPages, move, type PageItem } from "@/lib/pages";
import { cn, formatBytes } from "@/lib/utils";

type Pending = { name: string; progress: number };

const ORGANIZE = "pdf.organize";

export default function Home() {
  const { t, lang, setLang } = useI18n();
  const { me, problem, mustSignIn, signOut } = useAuth();
  const [ops, setOps] = useState<Operation[]>([]);
  const [opId, setOpId] = useState("");
  const [params, setParams] = useState<Params>({});
  const [pages, setPages] = useState<PageItem[]>([]);
  const [files, setFiles] = useState<FileInfo[]>([]);
  const [pending, setPending] = useState<Pending[]>([]);
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState<string | null>(null);
  const unwatch = useRef<(() => void) | null>(null);

  useEffect(() => {
    listOperations().then(setOps).catch((e: Error) => setError(e.message));
    return () => unwatch.current?.();
  }, []);

  const applicable = useMemo(() => applicableOperations(ops, files), [ops, files]);
  const op = applicable.find((o) => o.id === opId);
  const title = (o: Operation) => (lang === "vi" ? o.title_vi : o.title);

  // Keep the selection valid as files or operations change.
  useEffect(() => {
    if (applicable.length > 0 && !applicable.some((o) => o.id === opId)) {
      setOpId(applicable[0].id);
      setParams(defaultsFor(applicable[0].params_schema));
    }
  }, [applicable, opId]);

  // The organiser starts from the untouched document whenever its file changes.
  const organizeFile = op?.id === ORGANIZE ? files[0] : undefined;
  useEffect(() => {
    if (organizeFile?.pages) setPages(initialPages(organizeFile.pages));
  }, [organizeFile?.file_id, organizeFile?.pages]);

  const groups = useMemo(() => {
    const byGroup = new Map<string, Operation[]>();
    for (const o of applicable) byGroup.set(o.group, [...(byGroup.get(o.group) ?? []), o]);
    return [...byGroup.entries()];
  }, [applicable]);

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

  function removeFile(id: string) {
    setFiles((f) => f.filter((x) => x.file_id !== id));
    deleteFile(id).catch(() => {});
  }

  async function run() {
    if (!op) return;
    setError(null);
    unwatch.current?.();
    try {
      const body = op.id === ORGANIZE ? { pages } : params;
      const created = await createJob(op.id, files.map((f) => f.file_id), body);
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
  const hasEncrypted = files.some((f) => f.encrypted);

  return (
    <main className="mx-auto grid max-w-4xl gap-6 px-4 py-10">
      <header className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">KONVERT</h1>
          <p className="text-neutral-600 dark:text-neutral-400">{t("tagline")}</p>
        </div>
        <div className="flex items-center gap-2 text-sm">
          {me?.user && (
            <>
              <span title={me.user.email}>{me.user.name}</span>
              <Button variant="ghost" size="sm" onClick={() => signOut().catch((e: Error) => setError(e.message))}>
                {t("signOut")}
              </Button>
            </>
          )}
          {me?.login_available && !me.user && !mustSignIn && <GoogleButton />}
          <Button variant="outline" size="sm" onClick={() => setLang(lang === "vi" ? "en" : "vi")} aria-label="Language">
            {lang === "vi" ? "EN" : "VI"}
          </Button>
        </div>
      </header>

      {problem && !me?.user && (
        <p role="alert" className="rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:bg-amber-950 dark:text-amber-200">
          {t(`login_${problem}`)}
        </p>
      )}

      {mustSignIn ? (
        <section className="grid justify-items-center gap-4 rounded-xl border border-neutral-200 p-10 text-center dark:border-neutral-800">
          <h2 className="text-xl font-semibold">{t("signInTitle")}</h2>
          <p className="text-sm text-neutral-500">{t("signInWhy")}</p>
          <GoogleButton />
        </section>
      ) : (
        <FileDrop onFiles={onFiles} busy={pending.length > 0} />
      )}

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
          {files.map((f, i) => (
            <div
              key={f.file_id}
              data-testid="file-row"
              className="flex flex-wrap items-center gap-2 rounded-md border border-neutral-200 px-3 py-2 text-sm dark:border-neutral-800"
            >
              {(f.mime.startsWith("image/") || f.extension === "pdf") && !f.encrypted && (
                // eslint-disable-next-line @next/next/no-img-element -- tiny same-origin PNG from our API
                <img
                  src={previewUrl(f.file_id)}
                  alt=""
                  width={40}
                  height={40}
                  loading="lazy"
                  className="size-10 rounded border border-neutral-200 object-cover dark:border-neutral-800"
                  onError={(e) => (e.currentTarget.style.display = "none")}
                />
              )}
              <span className="mr-auto font-medium break-all">{f.name}</span>
              <span className="text-neutral-500">
                {f.extension.toUpperCase()}
                {f.pages ? ` · ${f.pages} ${t("pagesShort")}` : ""} · {formatBytes(f.size)}
              </span>
              {f.extension_mismatch && <span className="text-amber-600">⚠ {t("mismatch")}</span>}
              {f.encrypted && <span className="text-amber-600">🔒 {t("encrypted")}</span>}
              <div className="flex">
                <Button variant="ghost" size="sm" className="size-8 p-0" aria-label={t("moveUp")} disabled={i === 0} onClick={() => setFiles((l) => move(l, i, i - 1))}>
                  <ArrowUp className="size-4" aria-hidden />
                </Button>
                <Button variant="ghost" size="sm" className="size-8 p-0" aria-label={t("moveDown")} disabled={i === files.length - 1} onClick={() => setFiles((l) => move(l, i, i + 1))}>
                  <ArrowDown className="size-4" aria-hidden />
                </Button>
                <Button variant="destructive" size="sm" className="size-8 p-0" aria-label={t("removeFile")} onClick={() => removeFile(f.file_id)}>
                  <X className="size-4" aria-hidden />
                </Button>
              </div>
            </div>
          ))}
          {files.length > 1 && <p className="text-xs text-neutral-500">{t("mergeOrder")}</p>}
        </section>
      )}

      {files.length > 0 && applicable.length === 0 && ops.length > 0 && (
        <p className="text-sm text-neutral-500">{t("noApplicable")}</p>
      )}

      {op && (
        <section className="grid gap-4 rounded-xl border border-neutral-200 p-4 dark:border-neutral-800">
          <label className="grid gap-1 text-sm">
            <span className="text-neutral-600 dark:text-neutral-400">{t("operation")}</span>
            <select
              data-testid="operation-select"
              className="h-9 rounded-md border border-neutral-300 bg-transparent px-2 dark:border-neutral-700"
              value={opId}
              onChange={(e) => {
                setOpId(e.target.value);
                const next = applicable.find((o) => o.id === e.target.value);
                if (next) setParams(defaultsFor(next.params_schema));
              }}
            >
              {groups.map(([group, list]) => (
                <optgroup key={group} label={group.toUpperCase()}>
                  {list.map((o) => (
                    <option key={o.id} value={o.id}>
                      {title(o)}
                    </option>
                  ))}
                </optgroup>
              ))}
            </select>
          </label>

          {op.id === ORGANIZE && organizeFile?.pages ? (
            organizeFile.encrypted ? (
              <p className="text-sm text-amber-600">{t("encrypted")}</p>
            ) : (
              <PageGrid fileId={organizeFile.file_id} pageCount={organizeFile.pages} value={pages} onChange={setPages} />
            )
          ) : (
            <SchemaForm schema={op.params_schema} value={params} onChange={setParams} />
          )}

          {op.per_file && files.length > 1 && <p className="text-xs text-neutral-500">{t("batchHint")}</p>}
          {hasEncrypted && op.id !== "pdf.unlock" && <p className="text-sm text-amber-600">{t("encrypted")}</p>}
          <div>
            <Button onClick={run} disabled={active || pending.length > 0}>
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
          {job.fidelity && !job.fidelity.ok && (
            <ul className="text-sm text-amber-600">
              {job.fidelity.warnings.map((w) => (
                <li key={w}>⚠ {w}</li>
              ))}
            </ul>
          )}
          {job.status === "succeeded" && job.outputs.length > 1 && (
            <p className="text-sm text-neutral-500">{job.outputs.length} files (ZIP)</p>
          )}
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
