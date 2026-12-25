"use client";

import { KindRows } from "@/components/formats";
import type { Operation } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

/** What the files can become, one press each. */
export function Targets({ targets, from, onPick }: { targets: Map<string, Operation>; from: string; onPick: (op: Operation, format: string) => void }) {
  const { t } = useI18n();
  return (
    <section aria-label={t("turnInto")} className="grid gap-2">
      <h2 className="flex min-h-9 items-center font-display text-xl font-semibold tracking-tight">{t("turnInto")}</h2>
      <KindRows formats={[...targets.keys()]} from={from} prefix="to" onPick={(format) => onPick(targets.get(format)!, format)} />
    </section>
  );
}
