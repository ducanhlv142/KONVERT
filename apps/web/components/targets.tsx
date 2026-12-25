"use client";

import { Lettering } from "@/components/board";
import type { Operation } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { titleParts } from "@/lib/tools";

/** What the files can become, one press each. */
export function Targets({ targets, onPick }: { targets: Map<string, Operation>; onPick: (op: Operation, format: string) => void }) {
  const { t, lang } = useI18n();
  return (
    <section aria-label={t("turnInto")} className="grid gap-2">
      <h2 className="flex min-h-9 items-center font-display text-xl font-semibold tracking-tight">{t("turnInto")}</h2>
      <ul className="flex flex-wrap gap-2">
        {[...targets].map(([format, op]) => (
          <li key={format}>
            <button
              type="button"
              data-testid={`to-${format}`}
              title={titleParts(op, lang).name}
              aria-label={format.toUpperCase()}
              onClick={() => onPick(op, format)}
              className="tile grid h-12 min-w-20 cursor-pointer place-items-center rounded-md px-4 text-[#F5F7FA]"
            >
              <Lettering text={format.toUpperCase()} className="h-4" />
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
