"use client";

import { ArrowRight, Check, X } from "lucide-react";
import { useEffect, useState } from "react";

import { useCalm } from "@/lib/motion";
import { cn } from "@/lib/utils";

const LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789";
const noise = (n: number) => Array.from({ length: n }, () => LETTERS[Math.floor(Math.random() * LETTERS.length)]).join("");

export type BoardState = "idle" | "running" | "done" | "failed";
type Size = "sm" | "lg";

/** Spreads a short word over at least `cells` places, in the middle. */
export function spread(text: string, cells: number): string {
  const width = Math.max(cells, text.length);
  const left = Math.floor((width - text.length) / 2);
  return text.padStart(text.length + left).padEnd(width);
}

function Word({ text, shuffling, size }: { text: string; shuffling: boolean; size: Size }) {
  const [random, setRandom] = useState("");
  const width = Math.max(size === "lg" ? 5 : 3, text.length);
  useEffect(() => {
    if (!shuffling) return;
    setRandom(noise(width));
    const timer = setInterval(() => setRandom(noise(width)), 170);
    return () => clearInterval(timer);
  }, [shuffling, width]);

  const shown = shuffling && random ? random : spread(text, width);
  return (
    <span className="flex gap-[3px] [perspective:300px]">
      {[...shown].map((letter, i) => (
        <span
          key={i}
          className={cn(
            "board-cell grid place-items-center overflow-hidden rounded-[5px] font-board font-semibold text-kuvko-white",
            size === "lg" ? "h-[calc(var(--cell)*1.45)] w-(--cell) text-[calc(var(--cell)*0.64)]" : "h-10 w-7 text-lg sm:h-12 sm:w-8 sm:text-xl",
          )}
        >
          <span key={letter} className="animate-flap" style={shuffling ? { animationDuration: "130ms" } : { animationDelay: `${i * 45}ms` }}>
            {letter === " " ? "\u00a0" : letter}
          </span>
        </span>
      ))}
    </span>
  );
}

/** From one format to another, on a split-flap display. Decoration: the same is said in words nearby. */
export function Board({ from, to, state = "idle", size = "lg" }: { from: string; to: string; state?: BoardState; size?: Size }) {
  const calm = useCalm();
  const Icon = state === "done" ? Check : state === "failed" ? X : ArrowRight;
  return (
    <div aria-hidden className="flex flex-wrap items-center justify-center gap-2 [--cell:min(3.5rem,7.2cqi)] sm:gap-5" data-testid="board" data-state={state}>
      <Word text={from} shuffling={false} size={size} />
      <span
        key={state}
        className={cn(
          "relative grid place-items-center rounded-full text-white",
          size === "lg" ? "size-8 sm:size-12" : "size-8",
          state === "failed" ? "bg-bad" : state === "done" ? "animate-pop bg-[#1b8a53]" : "bg-accent",
        )}
      >
        {state === "running" && <span className="absolute inset-0 animate-ping rounded-full bg-accent opacity-50" />}
        {state === "done" && <span className="absolute inset-0 animate-ring rounded-full bg-[#1b8a53]" />}
        <Icon className={cn("relative", size === "lg" ? "size-4 sm:size-5" : "size-4")} strokeWidth={2.5} />
      </span>
      <Word text={to} shuffling={state === "running" && !calm} size={size} />
    </div>
  );
}

const PAIRS = [
  ["HEIC", "JPG"], ["DOCX", "PDF"], ["DWG", "PDF"], ["PDF", "XLSX"], ["MP4", "GIF"], ["MD", "DOCX"],
  ["CSV", "JSON"], ["EPUB", "AZW3"], ["SRT", "VTT"], ["WAV", "MP3"], ["TTF", "WOFF2"], ["RAR", "ZIP"],
];

/** The board on the start page, showing one example after the other. */
export function DemoBoard() {
  const calm = useCalm();
  const [n, setN] = useState(0);
  useEffect(() => {
    if (calm) return;
    const timer = setInterval(() => !document.hidden && setN((x) => (x + 1) % PAIRS.length), 2800);
    return () => clearInterval(timer);
  }, [calm]);
  return (
    <div className="@container w-full">
      <Board from={PAIRS[n][0]} to={PAIRS[n][1]} />
    </div>
  );
}
