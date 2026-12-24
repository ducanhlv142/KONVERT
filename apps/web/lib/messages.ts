import type { Lang } from "@/lib/i18n";
import catalogue from "@/lib/messages.vi.json";
import { term } from "@/lib/terms";

const VI: Record<string, string> = catalogue;
const CHECK = "Please check: {}."; // followed by the titles of options
const escape = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

// Those with the most fixed text first: "{}: {} letters look different." before any looser one.
const TEMPLATES = Object.keys(VI)
  .sort((a, b) => b.replaceAll("{}", "").length - a.replaceAll("{}", "").length)
  .map((key) => {
    const source = key.split("{}").map(escape).join("([\\s\\S]*?)");
    return { key, whole: new RegExp(`^${source}$`), start: new RegExp(`^${source}(?=\\s)`) };
  });

function fill(key: string, values: string[]): string {
  const words = key === CHECK ? values.map((v) => v.split("; ").map((x) => term("vi", x)).join("; ")) : values;
  return VI[key].replace(/\{(\d)\}/g, (_, n) => words[Number(n) - 1] ?? "");
}

/** The server words its messages in English; `tests/test_translations.py` keeps the catalogue complete. */
export function say(lang: Lang, text: string): string {
  if (lang !== "vi" || !text) return text;
  if (VI[text]) return VI[text];
  for (const { key, whole } of TEMPLATES) {
    const hit = whole.exec(text);
    if (hit) return fill(key, hit.slice(1));
  }
  // A known sentence with something after it, e.g. "… damaged or unsupported. (detail)".
  for (const { key, start } of TEMPLATES) {
    const hit = /[.:]$/.test(key) ? start.exec(text) : null;
    if (hit) return `${fill(key, hit.slice(1))} ${say(lang, text.slice(hit[0].length).trim())}`;
  }
  // "report.docx: This file …"
  const [, name, rest] = /^(.{1,200}?\.\w{1,8}): (.+)$/s.exec(text) ?? [];
  return rest ? `${name}: ${say(lang, rest)}` : text;
}
