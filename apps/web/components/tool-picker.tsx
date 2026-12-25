"use client";

import {
  Archive, ArrowRight, BookOpen, Braces, CalendarDays, Captions, ChevronDown, Clapperboard, Combine, Contact, Crop, Droplets, Eraser,
  FileImage, FileLock2, FileOutput, FileSpreadsheet, FileText, FileType2, Film, FlipHorizontal2, Hash, Image as ImageIcon,
  Images, LayoutGrid, type LucideIcon, LockOpen, MapPinOff, Music, Package, Presentation, RotateCw, Ruler, ScanLine,
  ScanText, Scaling, Scissors, Search, Shapes, Shrink, Stamp, SunMedium, Table2, Type, Wrench, X,
} from "lucide-react";
import { useMemo, useState } from "react";

import { Button } from "@/components/ui/button";
import type { Operation } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { byGroup, changesType, fileTypes, formatParam, groupName, searchTools, titleParts } from "@/lib/tools";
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
  "contacts.calendar": CalendarDays, "image.convert": ImageIcon, "media.convert_video": Clapperboard,
};

export function ToolIcon({ op, className }: { op: Pick<Operation, "id" | "group">; className?: string }) {
  const Icon = TOOL_ICONS[op.id] ?? GROUP_ICONS[op.group] ?? Wrench;
  return <Icon className={cn("size-5 shrink-0", className)} strokeWidth={1.75} aria-hidden />;
}

/** An index of all given tools with a search box. */
export function ToolPicker({
  ops,
  selected,
  onPick,
  heading,
  about,
  small = false,
}: {
  ops: Operation[];
  selected: string | null;
  onPick: (op: Operation, query: string) => void;
  heading: string;
  about?: string;
  small?: boolean;
}) {
  const { t, lang } = useI18n();
  const [query, setQuery] = useState("");
  // On phones the groups are folded, all but the opened one; wider screens show everything.
  const [group, setGroup] = useState<string | null>(null);

  const groups = useMemo(() => byGroup(ops), [ops]);
  const found = useMemo(() => searchTools(ops, query), [ops, query]);
  const searching = query.trim() !== "";
  // A search ranks the tools; without one they stay in their groups.
  const sections: [string | null, Operation[]][] = searching ? [[null, found]] : groups;

  return (
    <section aria-label={heading} className="@container grid grid-cols-[minmax(0,1fr)] gap-6">
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-4">
        <div>
          <h2 className={cn("font-display font-semibold tracking-tight", small ? "text-xl" : "text-2xl sm:text-3xl")}>{heading}</h2>
          {about && <p className="mt-1 text-muted">{about}</p>}
        </div>
        <label className={cn("relative block w-full", small ? "sm:w-72" : "sm:w-96")}>
          <span className="sr-only">{t("search")}</span>
          <Search className="pointer-events-none absolute top-1/2 left-3.5 size-4.5 -translate-y-1/2 text-muted" aria-hidden />
          <input
            data-testid="tool-search"
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && searching && found.length) onPick(found[0], query);
              if (e.key === "Escape") setQuery("");
            }}
            placeholder={t(small ? "search" : "searchHint")}
            className="h-12 w-full rounded-lg border border-line bg-surface pr-10 pl-10.5 text-base transition-shadow outline-none placeholder:text-muted focus:border-accent focus:shadow-[0_0_0_4px_var(--accent-soft)] [&::-webkit-search-cancel-button]:hidden"
          />
          {query && (
            <button type="button" aria-label={t("clearSearch")} onClick={() => setQuery("")} className="absolute top-1/2 right-1 grid size-10 -translate-y-1/2 cursor-pointer place-items-center rounded-md text-muted hover:text-ink">
              <X className="size-4" aria-hidden />
            </button>
          )}
        </label>
      </div>

      {searching && found.length === 0 && (
        <div className="grid justify-items-start gap-3 rounded-xl border border-dashed border-line p-6 text-muted">
          <p>{t("nothingFound")}</p>
          <Button variant="outline" onClick={() => setQuery("")}>
            {t("clearSearch")}
          </Button>
        </div>
      )}

      <div className={cn("gap-x-8", !searching && "@xl:columns-2 @5xl:columns-3")}>
        {sections.map(([g, list]) => {
          const folds = g !== null && groups.length > 2;
          const folded = folds && group !== g;
          return (
            <div key={g ?? "found"} className={cn("break-inside-avoid @xl:mb-7", !folds && "mb-7")}>
              {folds && (
                <h3 className="border-b border-line @xl:hidden">
                  <button
                    type="button"
                    aria-expanded={!folded}
                    onClick={() => setGroup(folded ? g : null)}
                    className="flex min-h-14 w-full cursor-pointer items-center gap-3 px-1.5 text-left font-semibold"
                  >
                    <span className="flex-1">{groupName(g, lang)}</span>
                    <span className="text-sm font-normal text-muted">{list.length}</span>
                    <ChevronDown className={cn("size-5 text-muted transition-transform", !folded && "rotate-180")} aria-hidden />
                  </button>
                </h3>
              )}
              {g && groups.length > 1 && <h3 className={cn("border-b-2 border-ink pb-2 font-semibold", folds && "hidden @xl:block")}>{groupName(g, lang)}</h3>}
              <ul className={cn(searching && "grid gap-x-8 @xl:grid-cols-2", folded && "hidden @xl:block", folds && !folded && "mb-4 @xl:mb-0")}>
                {list.map((op) => (
                  <Row key={op.id} op={op} selected={selected === op.id} onPick={() => onPick(op, query)} />
                ))}
              </ul>
            </div>
          );
        })}
      </div>
    </section>
  );
}

function Row({ op, selected, onPick }: { op: Operation; selected: boolean; onPick: () => void }) {
  const { t, lang } = useI18n();
  const { name, detail } = titleParts(op, lang);
  // Where the same comes out as went in, the file types say nothing new.
  const about = detail || (formatParam(op) || changesType(op) ? fileTypes(op) || t("anyFile") : "");
  return (
    <li className="break-inside-avoid border-b border-line">
      <button
        type="button"
        data-testid={`tool-${op.id}`}
        aria-pressed={selected}
        onClick={onPick}
        className={cn(
          "group flex min-h-12 w-full cursor-pointer items-center gap-3 px-1.5 py-2.5 text-left transition-colors hover:bg-raised",
          selected && "bg-accent-soft",
        )}
      >
        <ToolIcon op={op} className="text-muted transition-colors group-hover:text-accent-ink" />
        <span className="min-w-0 flex-1">
          <span className="block leading-snug">{name}</span>
          {about && <span className="block truncate text-sm text-muted">{about}</span>}
        </span>
        <ArrowRight className="size-4 shrink-0 -translate-x-1 text-accent-ink opacity-0 transition group-hover:translate-x-0 group-hover:opacity-100" aria-hidden />
      </button>
    </li>
  );
}
