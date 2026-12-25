"use client";

import { ArrowDown, ArrowUp, Trash2, X } from "lucide-react";
import { useState, type CSSProperties } from "react";

import { Lettering } from "@/components/board";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { previewUrl, type FileInfo } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { move } from "@/lib/pages";
import { formatBytes } from "@/lib/utils";

export type Pending = { id: number; name: string; progress: number };

/** The extension on a small sheet of paper, with the preview over it where there is one. */
function Sheet({ file }: { file: FileInfo }) {
  const [seen, setSeen] = useState(false);
  const visible = (file.mime.startsWith("image/") || file.extension === "pdf") && !file.encrypted;
  return (
    <span className="relative grid size-12 shrink-0 place-items-center overflow-hidden rounded-md border border-line bg-raised text-muted">
      <Lettering text={file.extension.slice(0, 5).toUpperCase()} className="h-2.5" />
      {visible && (
        // eslint-disable-next-line @next/next/no-img-element -- tiny same-origin PNG from our API
        <img
          src={previewUrl(file.file_id)}
          alt=""
          width={48}
          height={48}
          className="absolute inset-0 size-full animate-fade bg-surface object-cover"
          style={{ visibility: seen ? "visible" : "hidden" }}
          onLoad={() => setSeen(true)}
          onError={(e) => (e.currentTarget.style.display = "none")}
        />
      )}
    </span>
  );
}

export function FileList({
  files,
  pending,
  showOrder,
  locked,
  onChange,
  onRemove,
  onStop,
}: {
  files: FileInfo[];
  pending: Pending[];
  showOrder: boolean;
  locked: boolean;
  onChange: (files: FileInfo[]) => void;
  onRemove: (ids: string[]) => void;
  onStop: (id: number) => void;
}) {
  const { t } = useI18n();
  const total = files.reduce((sum, f) => sum + f.size, 0);
  return (
    <section aria-label={t("files")} className="grid gap-2">
      <div className="flex min-h-9 items-center justify-between gap-2">
        <h2 className="font-display text-xl font-semibold tracking-tight">
          {t("files")}
          {files.length > 1 && (
            <span className="ml-2 text-sm font-normal text-muted">
              {files.length} ({formatBytes(total)})
            </span>
          )}
        </h2>
        {files.length > 1 && (
          <Button variant="destructive" size="sm" disabled={locked} onClick={() => onRemove(files.map((f) => f.file_id))}>
            <Trash2 className="size-4" aria-hidden />
            {t("removeAll")}
          </Button>
        )}
      </div>

      {files.map((f, i) => (
        <div
          key={f.file_id}
          data-testid="file-row"
          style={{ animationDelay: `${Math.min(i, 6) * 40}ms` } as CSSProperties}
          className="flex animate-rise items-center gap-3 rounded-lg border border-line bg-surface p-2.5"
        >
          <Sheet file={f} />
          <div className="min-w-0 flex-1">
            <p className="leading-snug font-medium break-words [overflow-wrap:anywhere]">{f.name}</p>
            <p className="text-sm text-muted">
              {f.extension.toUpperCase()}
              {f.pages ? `, ${f.pages} ${t("pagesShort")}` : ""}, {formatBytes(f.size)}
            </p>
            {f.extension_mismatch && <p className="text-sm text-warn">⚠ {t("mismatch")}</p>}
            {f.encrypted && <p className="text-sm text-warn">🔒 {t("encrypted")}</p>}
          </div>
          <div className="flex shrink-0">
            {files.length > 1 && showOrder && (
              <>
                <Button variant="ghost" size="icon" className="size-8" aria-label={t("moveUp")} disabled={locked || i === 0} onClick={() => onChange(move(files, i, i - 1))}>
                  <ArrowUp className="size-4" aria-hidden />
                </Button>
                <Button variant="ghost" size="icon" className="size-8" aria-label={t("moveDown")} disabled={locked || i === files.length - 1} onClick={() => onChange(move(files, i, i + 1))}>
                  <ArrowDown className="size-4" aria-hidden />
                </Button>
              </>
            )}
            <Button variant="destructive" size="icon" className="size-8" aria-label={t("removeFile")} disabled={locked} onClick={() => onRemove([f.file_id])}>
              <X className="size-4" aria-hidden />
            </Button>
          </div>
        </div>
      ))}

      {pending.map((p) => (
        <div key={p.id} className="grid animate-rise gap-2 rounded-lg border border-line bg-surface p-3.5">
          <div className="flex items-center gap-3">
            <span className="min-w-0 flex-1 truncate">{p.name}</span>
            <span className="text-muted tabular-nums">{Math.round(p.progress * 100)}%</span>
            <Button variant="ghost" size="icon" className="-my-1.5 size-8" aria-label={`${t("stopUpload")}: ${p.name}`} title={t("stopUpload")} onClick={() => onStop(p.id)}>
              <X className="size-4" aria-hidden />
            </Button>
          </div>
          <Progress value={p.progress} label={`${t("uploading")}: ${p.name}`} />
        </div>
      ))}
      {files.length > 1 && showOrder && <p className="text-sm text-muted">{t("mergeOrder")}</p>}
    </section>
  );
}
