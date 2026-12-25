"use client";

import { ArrowRight, Check, X } from "lucide-react";
import { useEffect, useRef, useState, type CSSProperties } from "react";

import { ALPHABET, letterPath, setLine } from "@/lib/letters";
import { useCalm } from "@/lib/motion";
import { cn } from "@/lib/utils";

export type BoardState = "idle" | "running" | "done" | "failed";

/** Spreads a short word over at least `cells` places, in the middle. */
export function spread(text: string, cells: number): string {
  const width = Math.max(cells, text.length);
  const left = Math.floor((width - text.length) / 2);
  return text.padStart(text.length + left).padEnd(width);
}

/** A word in the lettering of the board, on one line. */
export function Lettering({ text, className }: { text: string; className?: string }) {
  const { places, width } = setLine(text);
  return (
    <svg aria-hidden viewBox={`-0.5 0 ${width + 1} 14`} className={cn("h-3.5 w-auto shrink-0", className)}>
      {[...text].map((letter, i) => (
        <path key={i} d={letterPath(letter)} transform={`translate(${places[i]} 0)`} className="letter" />
      ))}
    </svg>
  );
}

function Letter({ letter }: { letter: string }) {
  return (
    <svg viewBox="-5 -7 20 28">
      <path d={letterPath(letter)} className="letter" />
    </svg>
  );
}

/** One place of the board: the upper half falls and uncovers the next letter, as on the real thing. */
function Flap({ now, before, turn }: { now: string; before: string; turn: number }) {
  return (
    <span className="flap">
      <span className="flap-top">
        <Letter letter={now} />
      </span>
      <span className="flap-bottom">
        <Letter letter={before} />
      </span>
      {now === before ? null : (
        <span key={turn} className="contents">
          <span className="flap-top flap-fall">
            <Letter letter={before} />
          </span>
          <span className="flap-bottom flap-land">
            <Letter letter={now} />
          </span>
        </span>
      )}
    </span>
  );
}

const TURN_MS = 78;
const anyLetter = () => ALPHABET[Math.floor(Math.random() * ALPHABET.length)];

/** The letters on the way from the shown word to the next: every place turns a few times, the last ones longest. */
function useTurning(word: string, spinning: boolean) {
  const calm = useCalm();
  const [shown, setShown] = useState({ now: word, before: word, turn: 0 });
  const latest = useRef(word);
  useEffect(() => {
    if (!spinning && latest.current === word) return;
    const show = (next: string) => {
      const before = latest.current.length === next.length ? latest.current : next;
      latest.current = next;
      setShown((s) => ({ now: next, before, turn: s.turn + 1 }));
    };
    if (calm) return show(word);
    const start = spread(latest.current.trim(), word.length).slice(0, word.length);
    latest.current = start;
    let step = 0;
    const timer = setInterval(() => {
      step++;
      const next = [...word].map((letter, i) => {
        if (letter === " ") return " ";
        if (spinning) return anyLetter();
        return step > 2 + i || start[i] === letter ? letter : anyLetter();
      });
      show(next.join(""));
      if (!spinning && next.join("") === word) clearInterval(timer);
    }, TURN_MS);
    return () => clearInterval(timer);
  }, [word, spinning, calm]);
  // A longer word needs its places at once, before the first turn.
  return shown.now.length === word.length ? shown : { now: word, before: word, turn: shown.turn };
}

function Word({ text, cells, spinning }: { text: string; cells: number; spinning: boolean }) {
  const { now, before, turn } = useTurning(spread(text, cells), spinning);
  return (
    <span className="flex gap-(--gap)">
      {[...now].map((letter, i) => (
        <Flap key={i} now={letter} before={before[i]} turn={turn} />
      ))}
    </span>
  );
}

/**
 * From one format to another, on a split-flap display. Decoration: the same is said in words nearby.
 * `overFrom` and `overTo` lie over the two words, for controls.
 */
export function Board({
  from,
  to,
  state = "idle",
  cells = 3,
  className,
  overFrom,
  overTo,
}: {
  from: string;
  to: string;
  state?: BoardState;
  /** Places of each word at least. */
  cells?: number;
  className?: string;
  overFrom?: React.ReactNode;
  overTo?: React.ReactNode;
}) {
  const Icon = state === "done" ? Check : state === "failed" ? X : ArrowRight;
  const places = Math.max(cells, from.length) + Math.max(cells, to.length) + 1;
  return (
    <div className={cn("board", className)} style={{ "--places": places } as CSSProperties} data-testid="board" data-state={state} data-from={from} data-to={to}>
      <span className="relative">
        <span aria-hidden>
          <Word text={from} cells={cells} spinning={false} />
        </span>
        {overFrom}
      </span>
      <span aria-hidden key={state} className={cn("board-sign", state === "done" && "bg-good text-white", state === "failed" && "bg-wrong text-white")}>
        <Icon strokeWidth={2.75} className={cn(state === "running" && "animate-onward", state !== "idle" && state !== "running" && "animate-pop")} />
      </span>
      <span className="relative">
        <span aria-hidden>
          <Word text={to} cells={cells} spinning={state === "running"} />
        </span>
        {overTo}
      </span>
    </div>
  );
}

/** Goes through a list, one step every few seconds, unless the person wants calm or `still` is set. */
export function useRound(length: number, still = false, every = 3400): number {
  const calm = useCalm();
  const [n, setN] = useState(0);
  useEffect(() => {
    if (calm || still || length < 2) return;
    const timer = setInterval(() => !document.hidden && setN((x) => x + 1), every);
    return () => clearInterval(timer);
  }, [calm, still, length, every]);
  return length ? n % length : 0;
}
