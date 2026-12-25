"use client";

import { ArrowLeft, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { FormatChips, KindHeading, KindIcon, KindRows, SearchBox } from "@/components/formats";
import { ToolIcon } from "@/components/tool-picker";
import { Button } from "@/components/ui/button";
import type { Operation } from "@/lib/api";
import { byKind, kindName } from "@/lib/formats";
import { useI18n } from "@/lib/i18n";
import { findFormats, readable, targetsOf, titleParts, toolsFor } from "@/lib/tools";

/** What is asked for: the format a person has (""), or what to turn this one into. */
export type Asking = { from: string };

const USUAL = ["pdf", "docx", "xlsx", "pptx", "jpg", "png", "heic", "mp4", "mp3", "dwg", "epub", "zip"];

/** Two questions, one after the other: what do you have, and what should it become. */
export function FormatDialog({
  ops,
  asking,
  chosen,
  onAsk,
  onRoute,
  onTool,
  onClose,
}: {
  ops: Operation[];
  asking: Asking | null;
  /** What is on the board now. */
  chosen: { from: string; to: string };
  onAsk: (asking: Asking) => void;
  onRoute: (op: Operation, from: string, to: string) => void;
  onTool: (op: Operation, from: string) => void;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (!asking) return dialog.close();
    if (!dialog.open) dialog.showModal();
    // With a mouse one can type at once; on a touch screen the keyboard would cover the choices.
    const box = window.matchMedia("(pointer: fine)").matches ? dialog.querySelector("input") : null;
    (box ?? dialog.querySelector("h2"))?.focus();
  }, [asking]);

  return (
    <dialog
      ref={ref}
      data-testid="format-dialog"
      onClose={onClose}
      onClick={(e) => e.target === e.currentTarget && onClose()} // beside the box
      className="m-auto max-h-[min(46rem,100dvh)] w-full max-w-[68rem] flex-col overflow-hidden rounded-2xl border border-line bg-page p-0 text-ink shadow-2xl backdrop:bg-hall/75 open:flex open:animate-rise max-sm:h-dvh max-sm:max-h-none max-sm:max-w-none max-sm:rounded-none max-sm:border-0 sm:w-[calc(100%-3rem)]"
    >
      {asking && <Question key={asking.from} {...{ ops, chosen, onAsk, onRoute, onTool, onClose }} from={asking.from} />}
    </dialog>
  );
}

function Question({
  ops,
  from,
  chosen,
  onAsk,
  onRoute,
  onTool,
  onClose,
}: {
  ops: Operation[];
  from: string;
  chosen: { from: string; to: string };
  onAsk: (asking: Asking) => void;
  onRoute: (op: Operation, from: string, to: string) => void;
  onTool: (op: Operation, from: string) => void;
  onClose: () => void;
}) {
  const { t, lang } = useI18n();
  const [query, setQuery] = useState("");
  const list = useRef<HTMLDivElement>(null);
  const targets = useMemo(() => targetsOf(ops, from), [ops, from]);
  const tools = useMemo(() => (from ? toolsFor(ops, from) : []), [ops, from]);
  const all = useMemo(() => (from ? [...targets.keys()] : readable(ops)), [ops, from, targets]);
  const found = useMemo(() => findFormats(all, query), [all, query]);
  const kinds = byKind(found);
  const searching = query.trim() !== "";

  const pick = (format: string) => {
    if (!from) return onAsk({ from: format });
    const op = targets.get(format);
    if (op) onRoute(op, from, format);
  };
  const current = from ? (chosen.from === from ? chosen.to : undefined) : chosen.from;

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <header className="grid gap-4 border-b border-line bg-surface p-4 sm:px-6 sm:py-5">
        <div className="flex items-center gap-2">
          {from && (
            <Button variant="ghost" size="icon" onClick={() => onAsk({ from: "" })} aria-label={t("backToFrom")} title={t("backToFrom")} className="-ml-2 shrink-0">
              <ArrowLeft className="size-5" aria-hidden />
            </Button>
          )}
          <h2 tabIndex={-1} className="min-w-0 flex-1 font-display text-2xl font-semibold tracking-tight outline-none">
            {from ? t("turnThis", from.toUpperCase()) : t("chooseFrom")}
          </h2>
          <Button variant="ghost" size="icon" onClick={onClose} aria-label={t("close")} title={t("close")} className="-mr-2 shrink-0">
            <X className="size-5" aria-hidden />
          </Button>
        </div>
        {all.length > 12 && <SearchBox value={query} onChange={setQuery} onEnter={() => searching && found[0] && pick(found[0])} label={t("searchFormat")} testId="dialog-search" />}
      </header>

      <div className="flex min-h-0 flex-1">
        {!searching && !from && (
          <nav aria-label={t("kindsOf")} className="hidden w-72 shrink-0 overflow-y-auto border-r border-line p-3 md:block">
            {kinds.map(([kind, formats]) => (
              <button
                key={kind}
                type="button"
                onClick={() => list.current?.querySelector(`[data-kind=${kind}]`)?.scrollIntoView({ behavior: "smooth", block: "start" })}
                className="flex min-h-10 w-full cursor-pointer items-center gap-3 rounded-md px-3 text-left hover:bg-raised"
              >
                <KindIcon kind={kind} className="text-muted" />
                <span className="flex-1">{kindName(kind, lang)}</span>
                <span className="text-sm text-muted">{formats.length}</span>
              </button>
            ))}
          </nav>
        )}
        <div ref={list} className="grid min-w-0 flex-1 content-start gap-6 overflow-y-auto overscroll-contain p-4 sm:p-6">
          {!from && !searching && (
            <section>
              <h3 className="leading-10 font-semibold">{t("popular")}</h3>
              <FormatChips formats={USUAL.filter((f) => all.includes(f))} prefix="usual" current={current} onPick={pick} />
            </section>
          )}
          {found.length === 0 && <p className="text-muted">{t(searching ? "noFormat" : "noTargets")}</p>}
          {from || searching ? (
            <KindRows formats={found} from={from} prefix={from ? "into" : "from"} current={current} next={searching ? found[0] : undefined} onPick={pick} />
          ) : (
            kinds.map(([kind, formats]) => (
              <section key={kind} data-kind={kind} className="scroll-mt-4">
                <KindHeading kind={kind}>{kindName(kind, lang)}</KindHeading>
                <FormatChips formats={formats} prefix="from" current={current} onPick={pick} />
              </section>
            ))
          )}
          {!searching && tools.length > 0 && (
            <section className="border-t border-line pt-6">
              <h3 className="mb-3 font-semibold">{t("editThis", from.toUpperCase())}</h3>
              <ul className="grid gap-x-4 sm:grid-cols-2 lg:grid-cols-3">
                {tools.map((op) => (
                  <li key={op.id}>
                    <button type="button" data-testid={`do-${op.id}`} onClick={() => onTool(op, from)} className="flex min-h-11 w-full cursor-pointer items-center gap-3 rounded-md px-2 text-left hover:bg-raised">
                      <ToolIcon op={op} className="text-muted" />
                      {titleParts(op, lang).name}
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
