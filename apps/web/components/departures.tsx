"use client";

import { ChevronDown } from "lucide-react";
import { useMemo, useState } from "react";

import { Board, Lettering, useRound } from "@/components/board";
import type { Operation } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { groupName, resultLabel, sources, targetsOf, titleParts } from "@/lib/tools";
import { cn } from "@/lib/utils";

type Route = readonly [from: string, to: string];

const POPULAR: Route[] = [
  ["heic", "jpg"], ["docx", "pdf"], ["pdf", "docx"], ["dwg", "pdf"], ["mp4", "mp3"], ["vcf", "xlsx"],
];

/** A word of the board as a menu: the list of the system lies over it, so it works with keys and on phones. */
function Menu({ label, value, hint, onChange, children }: { label: string; value: string; hint: string; onChange: (format: string) => void; children: React.ReactNode }) {
  return (
    <label className="absolute inset-x-0 -top-8 bottom-0 cursor-pointer rounded-md outline-offset-4 has-focus-visible:outline-2 has-focus-visible:outline-(--accent-ink)">
      <span className="flex h-6 items-center gap-1 text-sm text-muted">
        {label}
        <ChevronDown className="size-4" aria-hidden />
      </span>
      <select
        aria-label={label}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="absolute inset-0 size-full cursor-pointer appearance-none bg-surface text-base text-ink opacity-0"
      >
        <option value="" disabled>
          {hint}
        </option>
        {children}
      </select>
    </label>
  );
}

/** The board of the start page: choose what becomes what, or take one of the usual ways below it. */
export function Departures({
  ops,
  picked,
  params,
  onRoute,
}: {
  ops: Operation[];
  picked: Operation | null;
  params: Record<string, unknown>;
  onRoute: (op: Operation, from: string, to: string) => void;
}) {
  const { t, lang } = useI18n();
  const [mine, setMine] = useState("");
  const [pointed, setPointed] = useState<number | null>(null);
  const [held, setHeld] = useState(false);

  const rows = useMemo(
    () => POPULAR.map((route) => ({ route, op: targetsOf(ops, route[0]).get(route[1]) })).filter(({ op }) => op || ops.length === 0),
    [ops],
  );
  const groups = useMemo(() => sources(ops), [ops]);
  const next = useRound(rows.length, held || picked !== null);
  const row = pointed ?? next;
  const own = picked ? (picked.inputs.includes(mine) ? mine : (picked.inputs[0] ?? "")) : "";
  const [from, to] = picked ? [own || t("files"), resultLabel(picked, params, own ? [{ extension: own }] : [])] : (rows[row]?.route ?? POPULAR[0]);
  const targets = useMemo(() => targetsOf(ops, own || from), [ops, own, from]);

  function go(start: string, wanted?: string) {
    const ways = targetsOf(ops, start);
    const usual = POPULAR.find(([f]) => f === start)?.[1] ?? "";
    const end = wanted ?? (ways.has(usual) ? usual : [...ways.keys()][0]);
    const op = ways.get(end);
    if (!op) return;
    setMine(start);
    onRoute(op, start, end);
  }

  return (
    <section
      aria-label={t("routes")}
      onPointerEnter={() => setHeld(true)}
      onPointerLeave={() => (setHeld(false), setPointed(null))}
      onFocus={() => setHeld(true)}
      onBlur={() => (setHeld(false), setPointed(null))}
      className="min-w-0 rounded-2xl border border-line bg-[#04060a] p-4 sm:p-6"
    >
      <div className="@container pt-8">
        <Board
          from={from.toUpperCase()}
          to={to.toUpperCase()}
          cells={4}
          className="[--flap-max:4.25rem]"
          overFrom={
            <Menu label={t("from")} value={own} hint={t("chooseFrom")} onChange={(f) => go(f)}>
              {groups.map(([group, formats]) => (
                <optgroup key={group} label={groupName(group, lang)}>
                  {formats.map((f) => (
                    <option key={f} value={f}>
                      {f.toUpperCase()}
                    </option>
                  ))}
                </optgroup>
              ))}
            </Menu>
          }
          overTo={
            <Menu label={t("to")} value={picked && targets.has(to.toLowerCase()) ? to.toLowerCase() : ""} hint={t("chooseTo")} onChange={(f) => go(own || from, f)}>
              {[...targets.keys()].map((f) => (
                <option key={f} value={f}>
                  {f.toUpperCase()}
                </option>
              ))}
            </Menu>
          }
        />
      </div>

      <ul className="mt-6 border-t border-line" aria-label={t("popular")}>
        {rows.map(({ route: [f, g], op }, i) => {
          const current = picked ? own === f && to.toLowerCase() === g : row === i;
          const title = op ? titleParts(op, lang).name : "";
          return (
            <li key={f + g} className="border-b border-line/70 last:border-b-0">
              <button
                type="button"
                data-testid={`route-${f}-${g}`}
                disabled={!op}
                aria-pressed={picked ? current : false}
                aria-label={`${f.toUpperCase()} ${t("to").toLowerCase()} ${g.toUpperCase()}`}
                onPointerEnter={() => setPointed(i)}
                onFocus={() => setPointed(i)}
                onClick={() => go(f, g)}
                className={cn(
                  "group flex min-h-11 w-full cursor-pointer items-center gap-3 rounded-md px-2 text-left transition-colors sm:gap-4",
                  current ? "text-ink" : "text-muted hover:text-ink",
                )}
              >
                <span aria-hidden className={cn("size-2 shrink-0 rounded-[2px] transition-colors", current ? "bg-accent" : "bg-line")} />
                <span className="w-14 shrink-0">
                  <Lettering text={f.toUpperCase()} />
                </span>
                <Lettering text=">" className="h-3 text-muted" />
                <span className="w-14 shrink-0">
                  <Lettering text={g.toUpperCase()} />
                </span>
                <span className="hidden min-w-0 flex-1 truncate text-right text-sm text-muted sm:block">{title}</span>
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
