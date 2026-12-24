"use client";

import {
  Archive, BookOpen, Braces, CalendarDays, Captions, Clapperboard, Combine, Crop, Droplets, Eraser,
  FileImage, FileLock2, FileOutput, FileSpreadsheet, FileText, FileType2, Film, FlipHorizontal2, Hash, Image as ImageIcon,
  Images, LayoutGrid, type LucideIcon, LockOpen, MapPinOff, Music, Package, Presentation, RotateCw, Ruler, ScanLine,
  Contact, Shapes,
  ScanText, Scaling, Scissors, Search, Shrink, Stamp, SunMedium, Table2, Type, Wrench, X,
} from "lucide-react";
import { useMemo, useState, type CSSProperties } from "react";

import { Button } from "@/components/ui/button";
import type { Operation } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { byGroup, fileTypes, groupHue, groupName, searchTools, toolTitle } from "@/lib/tools";
import { cn } from "@/lib/utils";

const GROUP_ICONS: Record<string, LucideIcon> = {
  pdf: FileText, office: FileSpreadsheet, image: ImageIcon, media: Clapperboard, ocr: ScanText, markup: Hash, data: Braces,
  ebook: BookOpen, cad: Ruler, drawing: Shapes, contacts: Contact, subtitle: Captions, font: Type, archive: Archive,
};
const TOOL_ICONS: Record<string, LucideIcon> = {
  "pdf.merge": Combine, "pdf.split": Scissors, "pdf.extract": FileOutput, "pdf.organize": LayoutGrid, "pdf.rotate": RotateCw,
  "pdf.compress": Shrink, "pdf.protect": FileLock2, "pdf.unlock": LockOpen, "pdf.watermark": Droplets, "pdf.page_numbers": Hash,
  "pdf.stamp_image": Stamp, "pdf.to_docx": FileText, "pdf.to_xlsx": Table2, "pdf.to_pptx": Presentation, "pdf.to_images": FileImage,
  "pdf.to_text": FileType2, "pdf.to_pdfa": Archive, "image.crop": Crop, "image.resize": Scaling, "image.rotate": RotateCw,
  "image.flip": FlipHorizontal2, "image.adjust": SunMedium, "image.compress": Shrink, "image.strip_metadata": MapPinOff,
  "image.remove_background": Eraser, "image.deskew": ScanLine, "image.to_pdf": Images, "media.convert_audio": Music,
  "media.trim": Scissors, "media.compress": Shrink, "media.to_gif": Film, "media.to_images": Images,
  "media.extract_subtitles": Captions, "archive.pack": Package, "ebook.comic_to_pdf": Images, "office.to_pdf": FileOutput,
  "contacts.calendar": CalendarDays,
};

export function ToolIcon({ op, className }: { op: Pick<Operation, "id" | "group">; className?: string }) {
  const Icon = TOOL_ICONS[op.id] ?? GROUP_ICONS[op.group] ?? Wrench;
  return (
    <span
      style={{ "--hue": groupHue(op.group) } as CSSProperties}
      className={cn(
        "grid size-10 shrink-0 place-items-center rounded-xl bg-[color-mix(in_oklab,var(--hue)_14%,transparent)] text-[color-mix(in_oklab,var(--hue)_82%,var(--ink))]",
        className,
      )}
    >
      <Icon className="size-5" aria-hidden />
    </span>
  );
}

/** Cards of all given tools with a search box and a filter by group. */
export function ToolPicker({
  ops,
  selected,
  onPick,
  heading,
  autoFocus = false,
}: {
  ops: Operation[];
  selected: string | null;
  onPick: (op: Operation, query: string) => void;
  heading: string;
  autoFocus?: boolean;
}) {
  const { t, lang } = useI18n();
  const [query, setQuery] = useState("");
  const [group, setGroup] = useState<string | null>(null);

  const groups = useMemo(() => byGroup(ops), [ops]);
  const active = groups.some(([g]) => g === group) ? group : null;
  const found = useMemo(() => searchTools(ops, query), [ops, query]);
  // A search ranks the tools; without one they stay in their groups.
  const sections: [string | null, Operation[]][] = query.trim() ? [[null, found]] : groups.filter(([g]) => !active || g === active);

  return (
    <section aria-label={heading} className="@container grid gap-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <h2 className="font-display text-xl font-semibold tracking-tight">{heading}</h2>
        <label className="relative block w-full sm:w-80">
          <span className="sr-only">{t("search")}</span>
          <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted" aria-hidden />
          <input
            data-testid="tool-search"
            type="search"
            autoFocus={autoFocus}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && query.trim() && found.length) onPick(found[0], query);
              if (e.key === "Escape") setQuery("");
            }}
            placeholder={t("searchHint")}
            className="h-11 w-full rounded-xl border border-line bg-surface pr-10 pl-9 text-sm transition-shadow outline-none placeholder:text-muted focus:border-accent focus:shadow-[0_0_0_4px_var(--accent-soft)] [&::-webkit-search-cancel-button]:hidden"
          />
          {query && (
            <button type="button" aria-label={t("clearSearch")} onClick={() => setQuery("")} className="absolute top-1/2 right-2 -translate-y-1/2 cursor-pointer rounded-md p-1 text-muted hover:text-ink">
              <X className="size-4" aria-hidden />
            </button>
          )}
        </label>
      </div>

      {groups.length > 1 && !query.trim() && (
        <div role="group" aria-label={t("groups")} className="-mx-4 flex gap-2 overflow-x-auto px-4 pb-1 [scrollbar-width:none] sm:mx-0 sm:flex-wrap sm:px-0">
          {[null, ...groups.map(([g]) => g)].map((g) => (
            <button
              key={g ?? "all"}
              type="button"
              aria-pressed={active === g}
              onClick={() => setGroup(g)}
              className={cn(
                "shrink-0 cursor-pointer rounded-full border px-3.5 py-1.5 text-sm transition-colors",
                active === g ? "border-ink bg-ink text-page" : "border-line bg-surface text-muted hover:border-accent hover:text-ink",
              )}
            >
              {g ? groupName(g, lang) : t("all")}
            </button>
          ))}
        </div>
      )}

      {query.trim() !== "" && found.length === 0 && (
        <div className="grid justify-items-center gap-3 rounded-2xl border border-dashed border-line p-8 text-center text-sm text-muted">
          <p>{t("nothingFound")}</p>
          <Button variant="outline" size="sm" onClick={() => setQuery("")}>
            {t("clearSearch")}
          </Button>
        </div>
      )}

      {sections.map(([g, list]) => (
        <div key={g ?? "found"} className="grid gap-3">
          {g && groups.length > 1 && !active && (
            <h3 className="flex items-center gap-2 text-sm font-medium text-muted">
              <span className="size-2 rounded-full" style={{ background: groupHue(g) }} aria-hidden />
              {groupName(g, lang)}
            </h3>
          )}
          <ul className="grid gap-2.5 @lg:grid-cols-2 @3xl:grid-cols-3">
            {list.map((op, i) => (
              <li key={op.id} className="animate-rise" style={{ animationDelay: `${Math.min(i, 8) * 30}ms` }}>
                <button
                  type="button"
                  data-testid={`tool-${op.id}`}
                  aria-pressed={selected === op.id}
                  onClick={() => onPick(op, query)}
                  style={{ "--hue": groupHue(op.group) } as CSSProperties}
                  className={cn(
                    "group flex h-full w-full cursor-pointer items-start gap-3 rounded-2xl border bg-surface p-3.5 text-left transition-[transform,border-color,box-shadow] duration-200 hover:-translate-y-0.5 hover:border-[var(--hue)] hover:shadow-(--shadow)",
                    selected === op.id ? "border-accent shadow-[0_0_0_3px_var(--accent-soft)]" : "border-line",
                  )}
                >
                  <ToolIcon op={op} className="transition-transform duration-300 group-hover:scale-110 group-hover:-rotate-6" />
                  <span className="grid min-w-0 gap-0.5">
                    <span className="text-sm leading-snug font-medium">{toolTitle(op, lang)}</span>
                    <span className="truncate text-xs text-muted">{fileTypes(op) || t("anyFile")}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </section>
  );
}
