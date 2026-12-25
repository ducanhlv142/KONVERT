/** How the page can show a result (the same kinds as `preview_output` in apps/api/routes/jobs.py). */
export type Look = "picture" | "text" | "video" | "sound";

const KINDS: Record<Look, string[]> = {
  picture: "pdf svg jpg png webp avif heic tiff bmp gif ico icns jp2 tga ppm pgm pbm pnm pcx qoi psd dds".split(" "),
  text: "txt md markdown csv tsv json jsonl yaml xml toml html htm tex typ rst org adoc wiki ipynb srt vtt ass vcf ics".split(" "),
  video: ["mp4", "m4v", "webm", "mov"],
  sound: ["mp3", "m4a", "wav", "ogg", "oga", "opus", "flac", "aac"],
};

export function lookOf(name: string): Look | null {
  const extension = name.includes(".") ? name.split(".").pop()!.toLowerCase() : "";
  return (Object.keys(KINDS) as Look[]).find((kind) => KINDS[kind].includes(extension)) ?? null;
}
