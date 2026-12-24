import choices from "@/lib/choices.json";
import type { Lang } from "@/lib/i18n";
import vi from "@/lib/terms.vi.json";

const VI: Record<string, string> = vi;
const CHOICES: Record<string, string[]> = choices;

/** Plugins describe their options in English; `tests/test_translations.py` keeps this complete. */
export const term = (lang: Lang, text: string) => (lang === "vi" ? (VI[text] ?? text) : text);

/** Readable name of one choice of an option, e.g. `mode` = `every_n`. */
export function choice(lang: Lang, param: string, value: string | number): string {
  const names = CHOICES[`${param}.${value}`] ?? CHOICES[String(value)];
  if (names) return names[lang === "vi" ? 1 : 0];
  return FORMAT_PARAMS.has(param) || /^a\d$/.test(String(value)) ? String(value).toUpperCase() : String(value);
}

/** Options that choose the file format of the result. */
export const FORMAT_PARAMS = new Set(["target", "format"]);
