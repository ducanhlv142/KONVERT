"use client";

import { Clock, EyeOff, Server } from "lucide-react";

import { DemoBoard } from "@/components/board";
import { GoogleButton } from "@/components/google-button";
import { useI18n } from "@/lib/i18n";

export function SignIn() {
  const { t } = useI18n();
  const facts = [
    [EyeOff, t("factPrivate")],
    [Clock, t("factDeleted")],
    [Server, t("factServer")],
  ] as const;
  return (
    <section className="mx-auto grid w-full max-w-2xl animate-rise justify-items-center gap-8 rounded-3xl border border-line bg-surface px-5 py-12 text-center shadow-(--shadow) sm:px-12 sm:py-16">
      <DemoBoard />
      <div className="grid gap-2">
        <h1 className="font-display text-3xl font-semibold tracking-tight text-balance sm:text-4xl">{t("signInTitle")}</h1>
        <p className="mx-auto max-w-md text-pretty text-muted">{t("signInWhy")}</p>
      </div>
      <GoogleButton />
      <ul className="grid gap-3 border-t border-line pt-6 text-left text-sm text-muted sm:grid-cols-3">
        {facts.map(([Icon, text]) => (
          <li key={text} className="flex items-start gap-2">
            <Icon className="mt-0.5 size-4 shrink-0 text-accent-ink" aria-hidden />
            {text}
          </li>
        ))}
      </ul>
    </section>
  );
}
