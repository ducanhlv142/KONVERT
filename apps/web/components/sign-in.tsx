"use client";

import { Board, useRound } from "@/components/board";
import { Facts } from "@/components/facts";
import { GoogleButton } from "@/components/google-button";
import { useI18n } from "@/lib/i18n";

const PAIRS = [["HEIC", "JPG"], ["DOCX", "PDF"], ["PDF", "XLSX"], ["DWG", "PDF"], ["MP4", "MP3"], ["EPUB", "MOBI"]];

export function SignIn() {
  const { t } = useI18n();
  const [from, to] = PAIRS[useRound(PAIRS.length)];
  return (
    <div data-theme="dark" className="grid min-h-[calc(100dvh-4rem)] content-center bg-hall py-12 text-ink">
      <div className="wrap grid gap-12">
        <div className="@container">
          <Board from={from} to={to} cells={4} className="justify-start [--flap-max:6.5rem]" />
        </div>
        <div className="grid justify-items-start gap-4">
          <h1 className="font-display text-4xl font-semibold tracking-tight text-balance sm:text-5xl">{t("signInTitle")}</h1>
          <p className="max-w-xl text-lg text-pretty text-muted">{t("signInWhy")}</p>
          <GoogleButton className="mt-2 h-12 px-6 text-base" />
        </div>
        <Facts />
      </div>
    </div>
  );
}
