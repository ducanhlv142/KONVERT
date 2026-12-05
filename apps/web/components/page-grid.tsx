"use client";

import { ChevronLeft, ChevronRight, Copy, RotateCcw, RotateCw, Trash2, Undo2 } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { thumbUrl } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { duplicateAt, initialPages, move, removeAt, rotateAt, type PageItem } from "@/lib/pages";
import { cn } from "@/lib/utils";

/** Thumbnail grid: drag to reorder (or use the arrow buttons, which also work on touch screens). */
export function PageGrid({
  fileId,
  pageCount,
  value,
  onChange,
}: {
  fileId: string;
  pageCount: number;
  value: PageItem[];
  onChange: (next: PageItem[]) => void;
}) {
  const { t } = useI18n();
  const [dragFrom, setDragFrom] = useState<number | null>(null);
  const [dragOver, setDragOver] = useState<number | null>(null);

  const icon = "size-4";
  const btn = "size-7 p-0";

  return (
    <div className="grid gap-3">
      <div className="flex items-center justify-between text-sm text-neutral-500">
        <span data-testid="page-summary">
          {value.length} / {pageCount} {t("pagesKept")}
        </span>
        <Button variant="ghost" size="sm" onClick={() => onChange(initialPages(pageCount))}>
          <Undo2 className={icon} aria-hidden />
          {t("reset")}
        </Button>
      </div>
      <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4" data-testid="page-grid">
        {value.map((item, i) => (
          <li
            key={`${item.page}-${i}`}
            draggable
            onDragStart={() => setDragFrom(i)}
            onDragOver={(e) => {
              e.preventDefault();
              setDragOver(i);
            }}
            onDragEnd={() => {
              setDragFrom(null);
              setDragOver(null);
            }}
            onDrop={(e) => {
              e.preventDefault();
              if (dragFrom !== null) onChange(move(value, dragFrom, i));
              setDragFrom(null);
              setDragOver(null);
            }}
            className={cn(
              "grid gap-1 rounded-lg border border-neutral-200 p-2 dark:border-neutral-800",
              dragFrom === i && "opacity-40",
              dragOver === i && dragFrom !== i && "border-indigo-500",
            )}
          >
            <div className="grid aspect-[3/4] place-items-center overflow-hidden rounded bg-neutral-100 dark:bg-neutral-900">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={thumbUrl(fileId, item.page)}
                alt={`${t("page")} ${item.page}`}
                loading="lazy"
                draggable={false}
                className="max-h-full max-w-full object-contain transition-transform"
                style={{ transform: `rotate(${item.rotate}deg) scale(${item.rotate % 180 ? 0.72 : 1})` }}
              />
            </div>
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium">{item.page}</span>
              <div className="flex">
                <Button variant="ghost" className={btn} aria-label={t("moveLeft")} disabled={i === 0} onClick={() => onChange(move(value, i, i - 1))}>
                  <ChevronLeft className={icon} aria-hidden />
                </Button>
                <Button variant="ghost" className={btn} aria-label={t("moveRight")} disabled={i === value.length - 1} onClick={() => onChange(move(value, i, i + 1))}>
                  <ChevronRight className={icon} aria-hidden />
                </Button>
              </div>
            </div>
            <div className="flex justify-between">
              <Button variant="ghost" className={btn} aria-label={t("rotateLeft")} onClick={() => onChange(rotateAt(value, i, -90))}>
                <RotateCcw className={icon} aria-hidden />
              </Button>
              <Button variant="ghost" className={btn} aria-label={t("rotateRight")} onClick={() => onChange(rotateAt(value, i, 90))}>
                <RotateCw className={icon} aria-hidden />
              </Button>
              <Button variant="ghost" className={btn} aria-label={t("duplicate")} onClick={() => onChange(duplicateAt(value, i))}>
                <Copy className={icon} aria-hidden />
              </Button>
              <Button variant="destructive" className={btn} aria-label={t("remove")} disabled={value.length === 1} onClick={() => onChange(removeAt(value, i))}>
                <Trash2 className={icon} aria-hidden />
              </Button>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
