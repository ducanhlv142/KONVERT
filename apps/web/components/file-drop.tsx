"use client";

import { Plus, Upload, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/** What the chosen tool wants, when a tool was picked before any file. */
export type Wanted = { title: string; formats: string[]; clear: () => void; /** The format the person said they have. */ source: string };

/** Calls `onFiles` for files dropped anywhere on the page or pasted; true while files are above the page. */
function useDroppedFiles(onFiles: (files: File[]) => void, busy: boolean): boolean {
  const [over, setOver] = useState(false);
  const latest = useRef({ onFiles, busy });
  useEffect(() => {
    latest.current = { onFiles, busy };
  });

  useEffect(() => {
    let depth = 0; // every element under the pointer sends its own enter and leave
    let ours = false; // a page or picture of this site is being dragged, not a file
    const start = () => void (ours = true);
    const end = () => void (ours = false);
    const carriesFiles = (e: DragEvent) => !ours && (e.dataTransfer?.types.includes("Files") ?? false);
    const take = (list: FileList | undefined | null) => {
      const files = Array.from(list ?? []);
      if (files.length && !latest.current.busy) latest.current.onFiles(files);
    };
    const enter = (e: DragEvent) => {
      if (!carriesFiles(e)) return;
      depth++;
      setOver(true);
    };
    const leave = (e: DragEvent) => {
      if (carriesFiles(e) && --depth <= 0) setOver(false);
    };
    const above = (e: DragEvent) => carriesFiles(e) && e.preventDefault();
    const drop = (e: DragEvent) => {
      if (!carriesFiles(e)) return;
      e.preventDefault();
      depth = 0;
      setOver(false);
      take(e.dataTransfer?.files);
    };
    const paste = (e: ClipboardEvent) => take(e.clipboardData?.files);
    window.addEventListener("dragstart", start);
    window.addEventListener("dragend", end);
    window.addEventListener("dragenter", enter);
    window.addEventListener("dragleave", leave);
    window.addEventListener("dragover", above);
    window.addEventListener("drop", drop);
    window.addEventListener("paste", paste);
    return () => {
      window.removeEventListener("dragstart", start);
      window.removeEventListener("dragend", end);
      window.removeEventListener("dragenter", enter);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("dragover", above);
      window.removeEventListener("drop", drop);
      window.removeEventListener("paste", paste);
    };
  }, []);
  return over;
}

/** Takes files from a click, from the clipboard, and dropped anywhere on the page. */
export function FileDrop({
  onFiles,
  busy,
  small = false,
  wanted = null,
}: {
  onFiles: (files: File[]) => void;
  busy: boolean;
  small?: boolean;
  wanted?: Wanted | null;
}) {
  const { t } = useI18n();
  const inputRef = useRef<HTMLInputElement>(null);
  const over = useDroppedFiles(onFiles, busy);
  const open = () => inputRef.current?.click();

  return (
    <div id="drop" className="scroll-mt-24">
      {over && (
        <div data-theme="dark" className="fixed inset-0 z-40 grid place-items-center bg-hall/90 p-4 text-ink">
          <div className="grid size-full place-items-center rounded-2xl border-2 border-dashed border-accent">
            <p className="flex animate-pop items-center gap-4 font-display text-3xl font-semibold sm:text-5xl">
              <Upload className="size-8 text-accent-ink sm:size-12" aria-hidden />
              {t("dropNow")}
            </p>
          </div>
        </div>
      )}

      {small ? (
        <Button variant="outline" onClick={open} disabled={busy} className="h-11 w-full border-dashed">
          <Plus className="size-4" aria-hidden />
          {t("addFiles")}
        </Button>
      ) : (
        <div
          onClick={open}
          className={cn(
            "grid cursor-pointer gap-4 rounded-xl border-2 border-dashed border-line p-5 transition-colors hover:border-accent sm:p-6",
            wanted && "border-accent",
            busy && "cursor-progress",
          )}
        >
          {wanted && (
            <p className="flex animate-rise items-center gap-3 text-sm" data-testid="wanted">
              <span className="min-w-0 flex-1">
                <strong className="block font-semibold">{wanted.title}</strong>
                {wanted.formats.length > 0 && (
                  <span className="block truncate text-muted">
                    {wanted.formats.slice(0, 6).join(", ").toUpperCase()}
                    {wanted.formats.length > 6 && "…"}
                  </span>
                )}
              </span>
              <Button variant="ghost" size="icon" className="shrink-0" aria-label={t("clearTool")} title={t("clearTool")} onClick={(e) => (e.stopPropagation(), wanted.clear())}>
                <X className="size-4" aria-hidden />
              </Button>
            </p>
          )}
          <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
            <Button data-choose size="lg" onClick={(e) => (e.stopPropagation(), open())} disabled={busy} className="w-full sm:w-auto sm:px-8">
              <Upload className="size-5" aria-hidden />
              {wanted?.source ? t("chooseThis", wanted.source.toUpperCase()) : t("choose")}
            </Button>
            <p className="min-w-48 flex-1 text-sm text-pretty text-muted [@media(pointer:coarse)]:hidden">{t("dropHint")}</p>
          </div>
        </div>
      )}
      <input
        ref={inputRef}
        data-testid="file-input"
        type="file"
        multiple
        hidden
        onChange={(e) => {
          onFiles(Array.from(e.target.files ?? []));
          e.target.value = "";
        }}
      />
    </div>
  );
}
