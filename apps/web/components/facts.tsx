"use client";

import { Clock, EyeOff, Server } from "lucide-react";

import { useI18n } from "@/lib/i18n";

/** What happens to the files of a person here. */
export function Facts() {
  const { t } = useI18n();
  const facts = [
    [EyeOff, t("factPrivate")],
    [Clock, t("factDeleted")],
    [Server, t("factServer")],
  ] as const;
  return (
    <ul className="grid gap-x-8 gap-y-4 border-t border-line pt-6 text-muted sm:grid-cols-3">
      {facts.map(([Icon, text]) => (
        <li key={text} className="flex items-start gap-3">
          <Icon className="mt-0.5 size-5 shrink-0 text-accent-ink" strokeWidth={1.75} aria-hidden />
          <span className="text-pretty">{text}</span>
        </li>
      ))}
    </ul>
  );
}
