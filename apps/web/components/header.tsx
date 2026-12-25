"use client";

import { LogOut, Moon, Sun } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { Lettering } from "@/components/board";
import { GoogleButton } from "@/components/google-button";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { isCalm } from "@/lib/motion";

type Theme = "light" | "dark";

/** Changes the colours in a circle that grows from the button, where the browser can. */
function ThemeButton() {
  const { t } = useI18n();
  const [theme, setTheme] = useState<Theme>("light");
  useEffect(() => setTheme(document.documentElement.dataset.theme === "dark" ? "dark" : "light"), []);

  function change(e: React.MouseEvent<HTMLButtonElement>) {
    const next: Theme = theme === "dark" ? "light" : "dark";
    const box = e.currentTarget.getBoundingClientRect();
    const [x, y] = [box.left + box.width / 2, box.top + box.height / 2];
    const apply = () => {
      document.documentElement.dataset.theme = next;
      localStorage.setItem("theme", next);
      setTheme(next);
    };
    if (!document.startViewTransition || isCalm()) return apply();
    const radius = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
    document
      .startViewTransition(apply)
      .ready.then(() =>
        document.documentElement.animate(
          { clipPath: [`circle(0 at ${x}px ${y}px)`, `circle(${radius}px at ${x}px ${y}px)`] },
          { duration: 420, easing: "ease-out", pseudoElement: "::view-transition-new(root)" },
        ),
      )
      .catch(() => {}); // skipped by the browser: the colours have changed anyway
  }

  const Icon = theme === "dark" ? Sun : Moon;
  return (
    <Button variant="ghost" size="icon" onClick={change} aria-label={t(theme === "dark" ? "light" : "dark")} title={t(theme === "dark" ? "light" : "dark")}>
      <Icon key={theme} className="size-4.5 animate-pop" aria-hidden />
    </Button>
  );
}

const initials = (name: string) =>
  name
    .split(/\s+/)
    .filter(Boolean)
    .slice(-2)
    .map((w) => w[0].toUpperCase())
    .join("");

export function Header({ onError }: { onError: (message: string) => void }) {
  const { t, lang, setLang } = useI18n();
  const { me, mustSignIn, signOut } = useAuth();
  return (
    <header data-theme="dark" className="sticky top-0 z-20 border-b border-line/60 bg-hall text-ink">
      <a href="#main" className="sr-only rounded-md bg-accent text-sm font-medium text-white focus:not-sr-only focus:absolute focus:top-3 focus:left-3 focus:z-10 focus:px-4 focus:py-2">
        {t("skip")}
      </a>
      <div className="wrap flex h-16 items-center justify-between gap-3">
        <Link href="/" aria-label="KONVERT" className="flex items-center gap-3 rounded-md">
          {/* eslint-disable-next-line @next/next/no-img-element -- a small local SVG */}
          <img src="/icon.svg" alt="" width={32} height={32} className="size-8" />
          <Lettering text="KONVERT" className="h-[15px]" />
        </Link>
        <div className="flex items-center gap-1">
          <ThemeButton />
          <Button variant="ghost" size="icon" onClick={() => setLang(lang === "vi" ? "en" : "vi")} aria-label={t("language")} title={t("language")}>
            {lang === "vi" ? "EN" : "VI"}
          </Button>
          {me?.user && (
            <span className="ml-2 flex items-center gap-2 text-sm">
              <span aria-hidden className="grid size-8 place-items-center rounded-full bg-accent-soft text-xs font-semibold text-accent-ink">
                {initials(me.user.name || me.user.email)}
              </span>
              <span className="hidden max-w-40 truncate sm:inline" title={me.user.email}>
                {me.user.name}
              </span>
              <Button variant="ghost" size="icon" aria-label={t("signOut")} title={t("signOut")} onClick={() => signOut().catch((e: Error) => onError(e.message))}>
                <LogOut className="size-4.5" aria-hidden />
              </Button>
            </span>
          )}
          {me?.login_available && !me.user && !mustSignIn && <GoogleButton className="ml-2 h-10 px-4" />}
        </div>
      </div>
    </header>
  );
}
