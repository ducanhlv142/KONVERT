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

export const viewport: Viewport = { themeColor: "#4f46e5", width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <I18nProvider>
          <AuthProvider>{children}</AuthProvider>
        </I18nProvider>
        {/* KUVKO brand v1.0.0: github.com/ducanhlv142/kuvko-brand */}
        <footer className="flex items-center justify-center gap-2 px-4 pb-8 pt-2 text-sm text-neutral-500">
          <span>by KUVKO</span>
          <picture>
            <source srcSet="/brand/kuvko-symbol-small-on-dark.svg" media="(prefers-color-scheme: dark)" />
            <img src="/brand/kuvko-symbol-small-color.svg" alt="KUVKO" className="h-5 w-auto" />
          </picture>
        </footer>
      </body>
    </html>
  );
}
