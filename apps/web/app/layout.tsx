import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

import { AuthProvider } from "@/lib/auth";
import { I18nProvider } from "@/lib/i18n";

import "./globals.css";

export const metadata: Metadata = {
  title: "KONVERT",
  description: "Convert and edit files. Private, self-hosted.",
  icons: { icon: "/icon.svg" },
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#F5F7FA" },
    { media: "(prefers-color-scheme: dark)", color: "#080B12" },
  ],
  width: "device-width",
  initialScale: 1,
};

// Before the first paint, so the page never flashes in the wrong colours.
const THEME = `try{document.documentElement.dataset.theme=localStorage.getItem("theme")||(matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light")}catch{}`;

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME }} />
      </head>
      <body>
        <I18nProvider>
          <AuthProvider>{children}</AuthProvider>
        </I18nProvider>
        {/* KUVKO brand v1.0.0: github.com/ducanhlv142/kuvko-brand */}
        <footer className="flex items-center justify-center gap-2 px-4 pt-6 pb-10 text-sm text-muted">
          <span>by KUVKO</span>
          {/* eslint-disable @next/next/no-img-element -- two small local SVGs, one per theme */}
          <img src="/brand/kuvko-symbol-small-color.svg" alt="KUVKO" className="h-5 w-auto dark:hidden" />
          <img src="/brand/kuvko-symbol-small-on-dark.svg" alt="KUVKO" className="hidden h-5 w-auto dark:block" />
        </footer>
      </body>
    </html>
  );
}
