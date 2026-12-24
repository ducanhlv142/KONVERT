"use client";

import { FolderOpen, Plus, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { DemoBoard } from "@/components/board";
import { Button } from "@/components/ui/button";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/** What the chosen tool wants, when a tool was picked before any file. */
export type Wanted = { title: string; formats: string[]; clear: () => void };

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

  const open = () => inputRef.current?.click();

  return (
    <div
      id="drop"
      onClick={open}
      className={cn(
        "group relative cursor-pointer scroll-mt-20 rounded-3xl bg-surface text-center shadow-(--shadow) transition-transform duration-300",
        small ? "px-4 py-5" : "px-4 py-10 sm:px-10 sm:py-14",
        over && "scale-[1.015]",
        busy && "cursor-progress",
      )}
    >
      <svg aria-hidden className="pointer-events-none absolute inset-0 size-full overflow-visible">
        <rect
          x="1"
          y="1"
          rx="23"
          className={cn(
            "h-[calc(100%-2px)] w-[calc(100%-2px)] fill-none stroke-2 transition-colors [stroke-dasharray:8_6]",
            over || busy ? "animate-march stroke-accent" : "stroke-line group-hover:stroke-accent",
          )}
        />
      </svg>

      {small ? (
        <p className="flex items-center justify-center gap-2 text-sm font-medium">
          <Plus className="size-4 text-accent-ink" aria-hidden />
          <button type="button" className="cursor-pointer rounded" onClick={(e) => (e.stopPropagation(), open())}>
            {over ? t("dropNow") : t("addFiles")}
          </button>
        </p>
      ) : (
        <div className="grid justify-items-center gap-6">
          <DemoBoard />
          <div className="grid gap-3">
            <h1 className="font-display text-3xl font-semibold tracking-tight text-balance sm:text-5xl">{t("headline")}</h1>
            <p className="mx-auto max-w-xl text-pretty text-muted">{t("tagline")}</p>
          </div>
          {wanted && (
            <p className="flex max-w-full animate-pop items-center gap-2 rounded-full bg-accent-soft py-1 pr-1 pl-4 text-sm text-accent-ink" data-testid="wanted">
              <span className="truncate">
                <strong className="font-semibold">{wanted.title}</strong>
                {wanted.formats.length > 0 && ` · ${wanted.formats.slice(0, 5).join(", ").toUpperCase()}${wanted.formats.length > 5 ? "…" : ""}`}
              </span>
              <Button variant="ghost" size="icon" className="size-7 shrink-0 rounded-full" aria-label={t("clearTool")} onClick={(e) => (e.stopPropagation(), wanted.clear())}>
                <X className="size-4" aria-hidden />
              </Button>
            </p>
          )}
          <div className="grid justify-items-center gap-2">
            <Button size="lg" onClick={(e) => (e.stopPropagation(), open())} disabled={busy}>
              <FolderOpen className="size-5" aria-hidden />
              {t("choose")}
            </Button>
            <p className="text-sm text-muted">{over ? t("dropNow") : t("dropHint")}</p>
          </div>
        </div>
      )}
      <input
        ref={inputRef}
        data-testid="file-input"
        type="file"
        multiple
        hidden
        onClick={(e) => e.stopPropagation()}
        onChange={(e) => {
          onFiles(Array.from(e.target.files ?? []));
          e.target.value = "";
        }}
      />
    </div>
  );
}
