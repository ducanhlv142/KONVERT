"use client";

import { ChevronDown } from "lucide-react";
import { useMemo, useState } from "react";

import { Board, Lettering, useRound } from "@/components/board";
import type { Operation } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { readable, resultLabel, targetsOf } from "@/lib/tools";
import { cn } from "@/lib/utils";

type Route = readonly [from: string, to: string];

export const POPULAR: Route[] = [
  ["docx", "pdf"], ["pdf", "docx"], ["heic", "jpg"], ["mp4", "mp3"], ["dwg", "pdf"], ["vcf", "xlsx"],
];

/** A word of the board as a button; above it, how many formats wait behind it. */
function Ask({ label, value, count, onClick, testId }: { label: string; value: string; count: number; onClick: () => void; testId: string }) {
  const { t } = useI18n();
  return (
    <button
      type="button"
      data-testid={testId}
      aria-haspopup="dialog"
      aria-label={`${label}: ${value.toUpperCase()}${count > 0 ? `, ${count} ${t("kindsOf")}` : ""}`}
      onClick={onClick}
      className="absolute -inset-x-1 -top-11 -bottom-1 flex cursor-pointer flex-col rounded-lg border border-transparent text-left transition-colors hover:border-accent-ink"
    >
      <span className="flex h-10 w-full items-center justify-between gap-2 px-1 text-sm">
        <span className="font-semibold">{label}</span>
        <span className="flex items-center gap-1 text-accent-ink">
          {count > 0 && count}
          <span className="hidden @md:inline">{t("kindsOf")}</span>
          <ChevronDown className="size-4.5" aria-hidden />
        </span>
      </span>
    </button>
  );
}

/** The board of the start page: choose what becomes what, or take one of the usual ways below it. */
export function Departures({
  ops,
  picked,
  source,
  params,
  onAsk,
  onRoute,
}: {
  ops: Operation[];
  picked: Operation | null;
  /** The format the person said they have, "" = not said yet. */
  source: string;
  params: Record<string, unknown>;
  onAsk: (from: string) => void;
  onRoute: (op: Operation, from: string, to: string) => void;
}) {
  const { t } = useI18n();
  const [pointed, setPointed] = useState<number | null>(null);
  const [held, setHeld] = useState(false);

  const rows = useMemo(
    () => POPULAR.map((route) => ({ route, op: targetsOf(ops, route[0]).get(route[1]) })).filter(({ op }) => op || ops.length === 0),
    [ops],
  );
  const next = useRound(rows.length, held || picked !== null);
  const row = pointed ?? next;
  const own = picked ? source || (picked.inputs[0] ?? "") : "";
  const [from, to] = picked ? [own || t("files"), resultLabel(picked, params, own ? [{ extension: own }] : [])] : (rows[row]?.route ?? POPULAR[0]);
  const start = own || from;

  return (
    <section
      aria-label={t("routes")}
      onPointerEnter={() => setHeld(true)}
      onPointerLeave={() => (setHeld(false), setPointed(null))}
      onFocus={() => setHeld(true)}
      onBlur={() => (setHeld(false), setPointed(null))}
      className="min-w-0 rounded-2xl border border-line bg-[#04060a] p-4 sm:p-6"
    >
      <div className="@container pt-10">
        <Board
          from={from.toUpperCase()}
          to={to.toUpperCase()}
          cells={4}
          className="[--flap-max:4.25rem]"
          overFrom={<Ask label={t("from")} value={from} count={useMemo(() => readable(ops).length, [ops])} onClick={() => onAsk("")} testId="ask-from" />}
          overTo={<Ask label={t("to")} value={to} count={useMemo(() => targetsOf(ops, start).size, [ops, start])} onClick={() => onAsk(start)} testId="ask-to" />}
        />
      </div>

      <h2 className="mt-7 border-t border-line pt-4 text-sm text-muted">{t("popular")}</h2>
      <ul className="mt-2 grid grid-cols-2 gap-2" aria-label={t("popular")}>
        {rows.map(({ route: [f, g], op }, i) => {
          const current = picked ? own === f && to.toLowerCase() === g : row === i;
          return (
            <li key={f + g}>
              <button
                type="button"
                data-testid={`route-${f}-${g}`}
                disabled={!op}
                aria-pressed={picked ? current : false}
                aria-label={`${f.toUpperCase()} ${t("to").toLowerCase()} ${g.toUpperCase()}`}
                onPointerEnter={() => setPointed(i)}
                onFocus={() => setPointed(i)}
                onClick={() => op && onRoute(op, f, g)}
                className={cn(
                  "flex h-12 w-full cursor-pointer items-center justify-center gap-2.5 rounded-lg border sm:gap-4 transition-colors",
                  current ? "border-accent bg-accent/15 text-ink" : "border-line text-muted hover:text-ink",
                )}
              >
                <Lettering text={f.toUpperCase()} />
                <Lettering text=">" className="h-3 text-accent-ink" />
                <Lettering text={g.toUpperCase()} />
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
