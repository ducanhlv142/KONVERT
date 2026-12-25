"use client";

import {
  Archive, BookOpen, Box, Braces, Captions, ChevronDown, Clapperboard, CodeXml, Contact, FileSpreadsheet, FileText,
  Image as ImageIcon, type LucideIcon, Music, Presentation, Ruler, Search, Type, X,
} from "lucide-react";
import { useMemo, useState } from "react";

import { aboutFormat, byKind, kindName, kindOf } from "@/lib/formats";
import { useI18n } from "@/lib/i18n";
import { findFormats } from "@/lib/tools";
import { cn } from "@/lib/utils";

const KIND_ICONS: Record<string, LucideIcon> = {
  document: FileText, sheet: FileSpreadsheet, slides: Presentation, image: ImageIcon, video: Clapperboard, sound: Music, drawing: Ruler,
  book: BookOpen, web: CodeXml, data: Braces, contacts: Contact, subtitle: Captions, font: Type, archive: Archive,
};

export function KindIcon({ kind, className }: { kind: string; className?: string }) {
  const Icon = KIND_ICONS[kind] ?? Box;
  return <Icon className={cn("size-5 shrink-0", className)} strokeWidth={1.75} aria-hidden />;
}

export function SearchBox({ value, onChange, onEnter, label, testId, className }: { value: string; onChange: (text: string) => void; onEnter?: () => void; label: string; testId: string; className?: string }) {
  const { t } = useI18n();
  return (
    <label className={cn("relative block w-full", className)}>
      <span className="sr-only">{label}</span>
      <Search className="pointer-events-none absolute top-1/2 left-3.5 size-4.5 -translate-y-1/2 text-muted" aria-hidden />
      <input
        data-testid={testId}
        type="search"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && onEnter) {
            e.preventDefault(); // or the same press would go on to the button that has the focus next
            onEnter();
          }
          if (e.key === "Escape" && value) {
            e.preventDefault(); // the first press empties the box, the next one closes a dialog around it
            onChange("");
          }
        }}
        placeholder={label}
        className="h-12 w-full rounded-lg border border-line bg-surface pr-10 pl-10.5 text-base transition-shadow outline-none placeholder:text-muted focus:border-accent focus:shadow-[0_0_0_4px_var(--accent-soft)] [&::-webkit-search-cancel-button]:hidden"
      />
      {value && (
        <button type="button" aria-label={t("clearSearch")} onClick={() => onChange("")} className="absolute top-1/2 right-1 grid size-10 -translate-y-1/2 cursor-pointer place-items-center rounded-md text-muted hover:text-ink">
          <X className="size-4" aria-hidden />
        </button>
      )}
    </label>
  );
}

type Chips = {
  formats: string[];
  /** Start of the test ids. */
  prefix: string;
  /** The chosen one. */
  current?: string;
  /** The one that Enter takes while searching. */
  next?: string;
  onPick: (format: string) => void;
};

/** One press for one format, with the program it belongs to: "DWG AutoCAD". */
export function FormatChips({ formats, prefix, current, next, onPick, onCard = false }: Chips & { onCard?: boolean }) {
  const { lang } = useI18n();
  return (
    <ul className="flex flex-wrap gap-1.5">
      {formats.map((format) => {
        const about = aboutFormat(format, lang);
        return (
          <li key={format}>
            <button
              type="button"
              data-testid={`${prefix}-${format}`}
              aria-pressed={format === current}
              onClick={() => onPick(format)}
              className={cn(
                "group flex h-10 cursor-pointer items-baseline gap-1.5 rounded-md border border-line px-3 leading-[2.375rem] transition-colors hover:border-accent hover:bg-accent hover:text-white aria-pressed:border-accent aria-pressed:bg-accent aria-pressed:text-white",
                onCard ? "bg-page" : "bg-surface",
                format === next && "border-accent ring-2 ring-accent/40",
              )}
            >
              <span className="font-semibold">{format.toUpperCase()}</span>
              {about && <span className="text-sm text-muted transition-colors group-hover:text-white group-aria-pressed:text-white">{about}</span>}
            </button>
          </li>
        );
      })}
    </ul>
  );
}

/** Formats in rows, one for each kind. The kind of `from` comes first: a video is mostly turned into another video. */
export function KindRows({ formats, from, ...chips }: Chips & { from: string }) {
  const { lang } = useI18n();
  const own = kindOf(from);
  const rows = byKind(formats).sort((a, b) => Number(b[0] === own) - Number(a[0] === own));
  return (
    <div className="@container">
      <div className="grid gap-5">
        {rows.map(([kind, list]) => (
          <section key={kind} className="grid gap-x-4 gap-y-1 @2xl:grid-cols-[13rem_minmax(0,1fr)]">
            <KindHeading kind={kind}>{kindName(kind, lang)}</KindHeading>
            <FormatChips formats={list} {...chips} />
          </section>
        ))}
      </div>
    </div>
  );
}

export const KindHeading = ({ kind, children }: { kind: string; children: React.ReactNode }) => (
  <h3 className="flex items-center gap-2.5 self-start leading-10 font-semibold">
    <KindIcon kind={kind} className="text-accent-ink" />
    {children}
  </h3>
);

/** Everything that can go in, in the open: press what you have. */
export function FormatWall({ formats, onPick }: { formats: string[]; onPick: (format: string) => void }) {
  const { t, lang } = useI18n();
  const [query, setQuery] = useState("");
  // On phones the kinds are folded, all but the opened one; wider screens show everything.
  const [open, setOpen] = useState<string | null>(null);
  const found = useMemo(() => findFormats(formats, query), [formats, query]);
  const searching = query.trim() !== "";
  const pick = (format: string) => {
    setQuery(""); // everything is in sight again for the next time
    onPick(format);
  };

  return (
    <section aria-label={t("chooseFrom")} data-testid="format-wall" className="@container grid grid-cols-[minmax(0,1fr)] gap-6">
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-4">
        <div className="max-w-2xl">
          <h2 className="font-display text-2xl font-semibold tracking-tight sm:text-3xl">{t("chooseFrom")}</h2>
          <p className="mt-1 text-pretty text-muted">{t("haveWhy", formats.length)}</p>
        </div>
        <SearchBox value={query} onChange={setQuery} onEnter={() => searching && found[0] && pick(found[0])} label={t("searchFormat")} testId="format-search" className="sm:w-96" />
      </div>
      {found.length === 0 && <p className="rounded-xl border border-dashed border-line p-6 text-muted">{t("noFormat")}</p>}
      <div className="gap-x-4 @3xl:columns-2 @6xl:columns-3">
        {byKind(found).map(([kind, list]) => {
          const folded = !searching && open !== kind;
          return (
            <div key={kind} className="break-inside-avoid border-b border-line bg-surface first:rounded-t-xl last:rounded-b-xl last:border-b-0 @3xl:mb-4 @3xl:rounded-xl @3xl:border @3xl:p-4 @3xl:last:border-b">
              <h3 className="font-semibold">
                <button type="button" aria-expanded={!folded} onClick={() => setOpen(folded ? kind : null)} className="flex min-h-16 w-full cursor-pointer items-center gap-3 px-4 py-2.5 text-left @3xl:hidden">
                  <KindIcon kind={kind} className="text-accent-ink" />
                  <span className="min-w-0 flex-1">
                    {kindName(kind, lang)}
                    <span className="block truncate text-sm font-normal text-muted">{list.slice(0, 6).join(", ").toUpperCase()}</span>
                  </span>
                  <span className="text-sm font-normal text-muted">{list.length}</span>
                  <ChevronDown className={cn("size-5 text-muted transition-transform", !folded && "rotate-180")} aria-hidden />
                </button>
                <span className="mb-3 hidden items-center gap-2.5 @3xl:flex">
                  <KindIcon kind={kind} className="text-accent-ink" />
                  <span className="flex-1">{kindName(kind, lang)}</span>
                  <span className="text-sm font-normal text-muted">{list.length}</span>
                </span>
              </h3>
              <div className={cn("px-4 pb-4 @3xl:block @3xl:p-0", folded && "hidden")}>
                <FormatChips onCard formats={list} prefix="have" next={searching ? found[0] : undefined} onPick={pick} />
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
