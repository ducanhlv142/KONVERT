import type { Lang } from "@/lib/i18n";

/** The program or device a file comes from, where that helps to recognise it: one text, or [vi, en]. */
type About = string | [vi: string, en: string];
type Kind = { vi: string; en: string; words: string; formats: Record<string, About> };

const comic: About = ["Truyện tranh", "Comics"];

/**
 * File formats the way people know them, the usual ones first. Only names and order: which formats
 * there are is said by the tools, and one that is missing here is still shown, under "other".
 */
export const KINDS: Record<string, Kind> = {
  document: {
    vi: "PDF, Word, văn bản", en: "PDF, Word, text", words: "van ban tai lieu document office",
    formats: { pdf: "", docx: "Word", doc: ["Word đời cũ", "Older Word"], txt: ["Chữ thuần", "Plain text"], odt: "LibreOffice", rtf: "WordPad", pages: "Apple Pages", wpd: "WordPerfect", fodt: "LibreOffice" },
  },
  sheet: {
    vi: "Excel, bảng tính", en: "Excel, spreadsheets", words: "bang tinh table office",
    formats: { xlsx: "Excel", xls: ["Excel đời cũ", "Older Excel"], csv: "", ods: "LibreOffice", numbers: "Apple Numbers", tsv: "", fods: "LibreOffice" },
  },
  slides: {
    vi: "PowerPoint, trình chiếu", en: "PowerPoint, slides", words: "trinh chieu presentation office",
    formats: { pptx: "PowerPoint", ppt: ["PowerPoint đời cũ", "Older PowerPoint"], odp: "LibreOffice", key: "Apple Keynote", fodp: "LibreOffice" },
  },
  image: {
    vi: "Ảnh", en: "Pictures", words: "hinh photo image",
    formats: {
      jpg: "", png: "", heic: "iPhone", webp: "Web", svg: "Vector", gif: ["Ảnh động", "Animated"], psd: "Photoshop", avif: "", tiff: ["Máy quét", "Scanners"], bmp: "Windows",
      ico: ["Icon Windows", "Windows icon"], icns: ["Icon Mac", "Mac icon"], jp2: "JPEG 2000", tga: "", dds: "Game", qoi: "", pcx: "", ppm: "", pgm: "", pbm: "", pnm: "",
    },
  },
  video: {
    vi: "Video", en: "Video", words: "phim movie clip",
    formats: { mp4: "", mov: "iPhone, Mac", mkv: "", avi: "", webm: "Web", wmv: "Windows", flv: "Flash", m4v: "Apple", mpg: "MPEG", "3gp": ["Điện thoại cũ", "Old phones"], ts: ["Truyền hình", "TV"], ogv: "" },
  },
  sound: {
    vi: "Nhạc, ghi âm", en: "Music, sound", words: "am thanh audio nhac tieng",
    formats: { mp3: "", wav: "", m4a: "iPhone, Mac", flac: "Lossless", aac: "", ogg: "", wma: "Windows", opus: "", amr: ["Ghi âm điện thoại", "Phone recordings"], aiff: "Mac", caf: "Apple", ac3: "Dolby", ape: "Monkey's Audio", wv: "WavPack", au: "", oga: "" },
  },
  drawing: {
    vi: "Bản vẽ, thiết kế", en: "Drawings, layouts", words: "ban ve thiet ke cad in an design",
    formats: {
      dwg: "AutoCAD", dxf: "AutoCAD", cdr: "CorelDRAW", vsdx: "Visio", vsd: ["Visio đời cũ", "Older Visio"], pub: "Publisher", cmx: "Corel", pmd: "PageMaker", odg: "LibreOffice", fodg: "LibreOffice",
      xps: "Windows", emf: "Windows", wmf: "Windows", emz: ["EMF nén", "Packed EMF"], wmz: ["WMF nén", "Packed WMF"], svgz: ["SVG nén", "Packed SVG"], wpg: "WordPerfect",
    },
  },
  book: {
    vi: "Sách điện tử", en: "Ebooks", words: "sach truyen book",
    formats: { epub: "", azw3: "Kindle", mobi: "Kindle", azw: "Kindle", cbz: comic, cbr: comic, fb2: "FictionBook", lit: "Microsoft Reader", lrf: "Sony Reader", pdb: "Palm" },
  },
  web: {
    vi: "Web, Markdown, LaTeX", en: "Web, Markdown, LaTeX", words: "code wiki trang web",
    formats: { html: "Web", htm: "Web", md: "Markdown", markdown: "", tex: "LaTeX", ipynb: "Jupyter", typ: "Typst", rst: "Sphinx", adoc: "AsciiDoc", org: "Emacs", wiki: "MediaWiki", mediawiki: "", textile: "", opml: "" },
  },
  data: {
    vi: "Dữ liệu", en: "Data", words: "du lieu",
    formats: { json: "", xml: "", yaml: "", yml: "", toml: "", jsonl: "", ndjson: "" },
  },
  contacts: {
    vi: "Danh bạ, lịch", en: "Contacts, calendars", words: "dien thoai iphone android outlook google phone",
    formats: { vcf: ["Danh bạ", "Contacts"], ics: ["Lịch", "Calendar"] },
  },
  subtitle: {
    vi: "Phụ đề", en: "Subtitles", words: "phu de phim sub",
    formats: { srt: "", vtt: "Web", ass: "Aegisub", ssa: "" },
  },
  font: {
    vi: "Phông chữ", en: "Fonts", words: "phong chu",
    formats: { ttf: "TrueType", otf: "OpenType", woff: "Web", woff2: "Web", ttc: ["Bộ phông", "Collection"] },
  },
  archive: {
    vi: "File nén", en: "Archives", words: "nen giai nen compress",
    formats: { zip: "", rar: "WinRAR", "7z": "7-Zip", tar: "", gz: "", bz2: "", xz: "", zst: "Zstandard", iso: ["Đĩa", "Disc"], cab: "Windows" },
  },
  other: { vi: "Khác", en: "Other", words: "", formats: {} },
};

const KIND_OF = new Map(Object.entries(KINDS).flatMap(([kind, { formats }]) => Object.keys(formats).map((f) => [f, kind] as const)));

export const kindOf = (format: string) => KIND_OF.get(format) ?? "other";
export const kindName = (kind: string, lang: Lang) => KINDS[kind][lang];

export function aboutFormat(format: string, lang: Lang): string {
  const about = KINDS[kindOf(format)].formats[format] ?? "";
  return typeof about === "string" ? about : about[lang === "vi" ? 0 : 1];
}

/** The formats by kind, kinds and formats in the order of the table. */
export function byKind(formats: Iterable<string>): [kind: string, formats: string[]][] {
  const given = new Set(formats);
  return Object.entries(KINDS)
    .map(([kind, { formats: known }]): [string, string[]] => [
      kind,
      kind === "other" ? [...given].filter((f) => !KIND_OF.has(f)).sort() : Object.keys(known).filter((f) => given.has(f)),
    ])
    .filter(([, list]) => list.length > 0);
}
