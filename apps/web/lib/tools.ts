import type { FileInfo, Operation, SchemaProp } from "@/lib/api";
import { KINDS, aboutFormat, byKind, kindOf } from "@/lib/formats";
import type { Lang } from "@/lib/i18n";
import { FORMAT_PARAMS } from "@/lib/terms";

type Group = { vi: string; en: string; words: string };

/** Order and names of the tool groups. An unknown group (a new plugin) still shows up. */
export const GROUPS: Record<string, Group> = {
  pdf: { vi: "PDF", en: "PDF", words: "acrobat" },
  office: { vi: "Word, Excel, PowerPoint", en: "Word, Excel, PowerPoint", words: "office van phong" },
  image: { vi: "Hình ảnh", en: "Images", words: "anh hinh photo picture" },
  media: { vi: "Video và âm thanh", en: "Video and audio", words: "phim nhac tieng music movie sound" },
  ocr: { vi: "Nhận dạng chữ (OCR)", en: "Text recognition (OCR)", words: "scan quet" },
  markup: { vi: "Markdown, LaTeX, web", en: "Markdown, LaTeX, web", words: "van ban code wiki" },
  data: { vi: "Dữ liệu", en: "Data", words: "bang table du lieu" },
  ebook: { vi: "Sách điện tử", en: "Ebooks", words: "kindle truyen sach" },
  cad: { vi: "Bản vẽ CAD", en: "CAD drawings", words: "autocad ban ve" },
  drawing: { vi: "Bản vẽ thiết kế", en: "Drawings and layouts", words: "corel coreldraw visio publisher pagemaker xps svg emf wmf thiet ke in an" },
  contacts: { vi: "Danh bạ và lịch", en: "Contacts and calendar", words: "dien thoai so sim iphone android outlook google lich hen su kien phone address book" },
  subtitle: { vi: "Phụ đề", en: "Subtitles", words: "phim sub" },
  font: { vi: "Phông chữ", en: "Fonts", words: "font chu" },
  archive: { vi: "File nén", en: "Archives", words: "nen giai nen winrar zip compress" },
};
const ORDER = Object.keys(GROUPS);

export const groupName = (group: string, lang: Lang) => GROUPS[group]?.[lang] ?? group;
export const toolTitle = (op: Operation, lang: Lang) => (lang === "vi" ? op.title_vi : op.title);

/** "Convert drawings (Visio, XPS…)" in two parts, so that a list stays easy to read. */
export function titleParts(op: Operation, lang: Lang): { name: string; detail: string } {
  const [, name, detail] = /^(.+?) \((.+)\)$/.exec(toolTitle(op, lang)) ?? [];
  return name ? { name, detail } : { name: toolTitle(op, lang), detail: "" };
}

/** Tools by group, in the order of GROUPS. */
export function byGroup(ops: Operation[]): [string, Operation[]][] {
  const map = new Map<string, Operation[]>();
  for (const op of ops) map.set(op.group, [...(map.get(op.group) ?? []), op]);
  const rank = (g: string) => (ORDER.includes(g) ? ORDER.indexOf(g) : ORDER.length);
  return [...map.entries()].sort((a, b) => rank(a[0]) - rank(b[0]));
}

/** Lower case without accents, so "chuyen anh" finds "Chuyển định dạng ảnh". */
export const plain = (text: string) =>
  text.normalize("NFD").replace(/\p{M}/gu, "").replace(/[đĐ]/g, "d").toLowerCase();

// What people type instead of the extension.
const ALIAS: Record<string, string[]> = {
  word: ["docx", "doc"], excel: ["xlsx", "xls"], powerpoint: ["pptx", "ppt"], jpeg: ["jpg"], iphone: ["heic"],
  markdown: ["md"], latex: ["tex"], notebook: ["ipynb"], autocad: ["dwg", "dxf"], kindle: ["azw3", "mobi"],
  tif: ["tiff"], photoshop: ["psd"], "7zip": ["7z"], winrar: ["rar"], htm: ["html"], jupyter: ["ipynb"],
  vcard: ["vcf"], ical: ["ics"], corel: ["cdr"], coreldraw: ["cdr"], visio: ["vsdx", "vsd"], publisher: ["pub"],
  keynote: ["key"], wordperfect: ["wpd"],
};
const FILLER = new Set(["sang", "to", "thanh", "qua", "chuyen", "doi", "file", "convert", "into", "->", "→"]);

const tokens = (query: string) =>
  plain(query)
    .split(/[\s,.>→-]+/)
    .filter(Boolean);

/** True when a word of the text starts like this: "word" is not found in "password". */
const says = (text: string, start: string) => ` ${text.replace(/[^\p{L}\p{N}]+/gu, " ")}`.includes(` ${start}`);

const formatsOf = (token: string) => ALIAS[token] ?? [token];

function score(op: Operation, words: string[]): number {
  const titles = plain(`${op.title} ${op.title_vi}`);
  const group = GROUPS[op.group];
  const around = plain(`${group?.vi ?? ""} ${group?.en ?? ""} ${group?.words ?? ""}`);
  let total = 0;
  for (const word of words) {
    const formats = formatsOf(word);
    if (says(titles, word)) total += 6;
    else if (formats.some((f) => op.inputs.includes(f) || op.outputs.includes(f))) total += 3;
    else if (word.length > 1 && says(around, word)) total += 2;
    else if (word.length > 1 && [...op.inputs, ...op.outputs].some((f) => f.startsWith(word))) total += 1;
    else return 0;
  }
  // "heic jpg": from the first to the last.
  const [first, last] = [formatsOf(words[0]), formatsOf(words[words.length - 1])];
  if (words.length > 1 && first.some((f) => op.inputs.includes(f)) && last.some((f) => op.outputs.includes(f))) {
    total += first.some((f) => op.outputs.includes(f)) && !targetFrom(op, words) ? 1 : 5;
  }
  return total;
}

/** Tools that match every word of the query (name, group, or file type), best first. */
export function searchTools(ops: Operation[], query: string): Operation[] {
  const all = tokens(query);
  const words = all.filter((w) => !FILLER.has(w));
  if (words.length === 0) return all.length ? searchTitles(ops, all) : ops;
  return ops
    .map((op) => ({ op, points: score(op, words) }))
    .filter((x) => x.points > 0)
    .sort((a, b) => b.points - a.points)
    .map((x) => x.op);
}

const searchTitles = (ops: Operation[], words: string[]) =>
  ops.filter((op) => words.every((w) => says(plain(`${op.title} ${op.title_vi}`), w)));

/** The option that sets the format of the result, if the tool has one. */
export function formatParam(op: Operation): string | null {
  return Object.entries(op.params_schema.properties ?? {}).find(([k, p]) => FORMAT_PARAMS.has(k) && p.enum)?.[0] ?? null;
}

const few = (list: string[], n: number) =>
  list.slice(0, n).join(", ").toUpperCase() + (list.length > n ? ` +${list.length - n}` : "");

/** False for tools that work on a file and give back the same kind. */
export const changesType = (op: Operation) => op.inputs.length === 0 || !op.outputs.every((f) => op.inputs.includes(f));

/** "DOCX, DOC +12 → PDF", or only what goes in when the same comes out. Empty = any file. */
export function fileTypes(op: Operation): string {
  if (op.inputs.length === 0 || !changesType(op)) return few(op.inputs, 4);
  return `${few(op.inputs, 2)} → ${few(op.outputs, 3)}`;
}

/** The choices of an option that all these kinds of files have. */
export function choicesFor(prop: SchemaProp, extensions: string[]): (string | number)[] {
  const all = prop.enum ?? [];
  const left = all.filter((c) => !extensions.some((e) => prop.not_from?.[e]?.includes(c)));
  return left.length ? left : all;
}

/** False for options that do nothing with these files or with the other values. */
export const isShown = (prop: SchemaProp, values: Record<string, unknown>, extensions: string[]) =>
  Object.entries(prop.show_if ?? {}).every(([key, wanted]) => wanted.includes(values[key] as string)) &&
  (!prop.only_for || extensions.length === 0 || extensions.some((e) => prop.only_for!.includes(e)));

/** The format to start with: the current one, unless the file has it already or cannot become it. */
export function startFormat(op: Operation, extensions: string[], current: unknown): string | null {
  const key = formatParam(op);
  if (!key) return null;
  const choices = choicesFor(op.params_schema.properties![key], extensions).map(String);
  const fresh = choices.filter((c) => !extensions.includes(c));
  return fresh.includes(String(current)) ? String(current) : (fresh[0] ?? choices[0] ?? null);
}

/** "heic to jpg": the wanted result, as far as the tool can make it. */
export function targetFrom(op: Operation, query: string | string[]): string | null {
  const key = formatParam(op);
  if (!key) return null;
  const choices = (op.params_schema.properties?.[key].enum ?? []).map(String);
  const words = typeof query === "string" ? tokens(query) : query;
  for (const word of [...words].reverse()) {
    const hit = formatsOf(word).find((f) => choices.includes(f));
    if (hit) return hit;
  }
  return null;
}

// The formats people ask for most come first; the rest follow in the order of the tools.
const COMMON = ["pdf", "docx", "xlsx", "pptx", "jpg", "png", "webp", "svg", "mp4", "mp3", "gif", "txt", "csv", "epub"];

/** What a file of this kind can become, each format with the tool that fits best: the one made for just that. */
export function targetsOf(ops: Operation[], from: string): Map<string, Operation> {
  const able = byGroup(ops.filter((op) => op.inputs.includes(from))).flatMap(([, list]) => list);
  able.sort((a, b) => a.outputs.length - b.outputs.length);
  const found = new Map<string, Operation>();
  for (const op of able) {
    const key = formatParam(op);
    // Without a choice of format, a tool with several outputs only gives back what it got.
    const made = key ? choicesFor(op.params_schema.properties![key], [from]).map(String) : op.outputs.length === 1 ? op.outputs : [];
    for (const to of made) {
      if (to !== from && op.outputs.includes(to) && !found.has(to)) found.set(to, op);
    }
  }
  const rank = (f: string) => (COMMON.includes(f) ? COMMON.indexOf(f) : COMMON.length);
  return new Map([...found].sort((a, b) => rank(a[0]) - rank(b[0])));
}

/** What all of these files can become together, with one tool for all of them. */
export function sharedTargets(ops: Operation[], extensions: string[]): Map<string, Operation> {
  const [first, ...rest] = extensions.map((e) => targetsOf(ops, e));
  if (!first) return new Map();
  return new Map([...first].filter(([to, op]) => rest.every((m) => m.get(to)?.id === op.id)));
}

/** Every format that can go in, in the order they are shown. */
export const readable = (ops: Operation[]): string[] =>
  byKind(ops.filter((op) => op.group !== "debug").flatMap((op) => op.inputs)).flatMap(([, formats]) => formats);

/** Tools that work on such a file and give the same kind back: merge, compress, crop… */
export const toolsFor = (ops: Operation[], from: string): Operation[] => {
  const converts = new Set([...targetsOf(ops, from).values()].map((op) => op.id));
  return byGroup(ops.filter((op) => op.inputs.includes(from) && !converts.has(op.id))).flatMap(([, list]) => list);
};

/** Formats that fit every word: "word", "autocad", "iphone", "doc", "ảnh". */
export function findFormats(formats: string[], query: string): string[] {
  const words = tokens(query).filter((w) => !FILLER.has(w));
  const points = (format: string) => {
    const kind = KINDS[kindOf(format)];
    const about = plain(`${aboutFormat(format, "vi")} ${aboutFormat(format, "en")}`);
    const around = plain(`${kind.vi} ${kind.en} ${kind.words}`);
    let total = 0;
    for (const word of words) {
      if (format === word || ALIAS[word]?.includes(format)) total += 4;
      else if (format.startsWith(word)) total += 3;
      else if (says(about, word)) total += 2;
      else if (word.length > 1 && says(around, word)) total += 1;
      else return 0;
    }
    return total;
  };
  if (words.length === 0) return formats;
  return formats
    .map((format) => ({ format, n: points(format) }))
    .filter((x) => x.n > 0)
    .sort((a, b) => b.n - a.n)
    .map((x) => x.format);
}

/** What the board shows on the right: the format of the result. */
export function resultLabel(op: Operation, params: Record<string, unknown>, files: Pick<FileInfo, "extension">[] = []): string {
  const key = formatParam(op);
  const chosen = key ? String(params[key] ?? "") : "";
  if (chosen && chosen !== "desktop") return chosen.toUpperCase();
  if (op.outputs.length === 1) return op.outputs[0].toUpperCase();
  const same = files[0]?.extension;
  return (same && op.outputs.includes(same) ? same : (op.outputs[0] ?? "")).toUpperCase();
}

/** Minutes until a result is deleted; 0 when it is gone. */
export const minutesLeft = (expiresAt: string, now = Date.now()) =>
  Math.max(0, Math.ceil((new Date(expiresAt).getTime() - now) / 60_000));
