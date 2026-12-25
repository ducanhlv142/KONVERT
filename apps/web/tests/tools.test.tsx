import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Board, spread } from "@/components/board";
import type { Operation } from "@/lib/api";
import { say } from "@/lib/messages";
import { choice, term } from "@/lib/terms";
import { setLine } from "@/lib/letters";
import { lookOf } from "@/lib/look";
import { byGroup, choicesFor, fileTypes, isShown, minutesLeft, plain, resultLabel, searchTools, sharedTargets, sources, startFormat, targetFrom, targetsOf, titleParts } from "@/lib/tools";

const op = (id: string, title: string, title_vi: string, inputs: string[], outputs: string[], target?: string[]): Operation => ({
  id,
  title,
  title_vi,
  group: id.split(".")[0],
  input_types: [],
  output_types: [],
  inputs,
  outputs,
  min_inputs: 1,
  max_inputs: 1,
  params_schema: target ? { properties: { target: { enum: target, default: target[0] } } } : {},
});

const IMAGE = ["jpg", "png", "heic", "webp"];
const convert = op("image.convert", "Convert image format", "Chuyển định dạng ảnh", IMAGE, IMAGE, ["png", "jpg", "webp"]);
const crop = op("image.crop", "Crop image", "Cắt ảnh", IMAGE, IMAGE);
const merge = op("pdf.merge", "Merge PDFs", "Gộp PDF", ["pdf"], ["pdf"]);
const office = op("office.to_pdf", "Office to PDF", "Office sang PDF", ["docx", "xlsx"], ["pdf"]);
const cad = op("cad.dxf_convert", "CAD: DWG or DXF to PDF", "CAD: DWG hoặc DXF sang PDF", ["dwg", "dxf"], ["pdf", "png"], ["pdf", "png"]);
const ops = [cad, crop, convert, merge, office];
const ids = (query: string) => searchTools(ops, query).map((o) => o.id);

describe("from one format to another", () => {
  const toPdf = op("image.to_pdf", "Images to PDF", "Ảnh sang PDF", IMAGE, ["pdf"]);
  const read = op("ocr.images_to_pdf", "OCR to PDF", "OCR sang PDF", IMAGE, ["pdf"]);
  const cutOut = op("image.remove_background", "Remove background", "Xoá nền ảnh (AI)", IMAGE, ["png", "webp"]);
  const all = [read, cutOut, ...ops, toPdf];

  it("lists what a file can become, each with the tool made for it", () => {
    const targets = targetsOf(all, "heic");
    expect([...targets.keys()]).toEqual(["pdf", "jpg", "png", "webp"]);
    expect(targets.get("pdf")).toBe(toPdf); // not text recognition, which is for scans
    expect(targets.get("png")).toBe(convert); // not the tool that also happens to write PNG
    expect([...targetsOf(all, "pdf").keys()]).toEqual([]); // merging gives back the same
    expect([...targetsOf(all, "png").keys()]).not.toContain("png");
    expect([...targetsOf(all, "qwerty").keys()]).toEqual([]);
  });

  it("offers for several files only what all of them can become together", () => {
    expect([...sharedTargets(all, ["png", "heic"]).keys()]).toEqual(["pdf", "jpg", "webp"]);
    expect([...sharedTargets(all, ["png", "docx"]).keys()]).toEqual([]); // both to PDF, but not with one tool
    expect(sharedTargets(all, []).size).toBe(0);
  });

  it("names every format once in the menu", () => {
    const formats = sources(all).flatMap(([, list]) => list);
    expect(formats).toHaveLength(new Set(formats).size);
    expect(formats).toContain("dwg");
    expect(formats).not.toContain("pdf"); // nothing here turns a PDF into something else
  });

  it("splits long titles", () => {
    expect(titleParts(cutOut, "vi")).toEqual({ name: "Xoá nền ảnh", detail: "AI" });
    expect(titleParts(cutOut, "en")).toEqual({ name: "Remove background", detail: "" });
  });
});

describe("looking at a result", () => {
  it("goes by the ending of the name", () => {
    expect(["a.PDF", "b/c.docx", "Danh bạ.csv", "x.webm", "x.flac", "no-ending"].map(lookOf)).toEqual(["picture", null, "text", "video", "sound", null]);
  });

  it("sets narrow letters closer", () => {
    expect(setLine("HEIC").width).toBeLessThan(setLine("DOCX").width);
    expect(setLine("").width).toBe(0);
  });
});

describe("finding a tool", () => {
  it("ignores accents and capital letters", () => {
    expect(plain("Đổi ĐỊNH dạng")).toBe("doi dinh dang");
    expect(ids("gop pdf")[0]).toBe("pdf.merge");
    expect(ids("Gộp")).toEqual(["pdf.merge"]);
  });

  it("understands formats, everyday names and direction", () => {
    expect(ids("heic jpg")[0]).toBe("image.convert");
    expect(ids("word sang pdf")[0]).toBe("office.to_pdf");
    expect(ids("autocad")).toEqual(["cad.dxf_convert"]);
    expect(ids("qwerty")).toEqual([]);
    const lock = op("pdf.protect", "Add password", "Đặt mật khẩu", ["pdf"], ["pdf"]);
    expect(searchTools([lock, office], "word pdf")).toEqual([office]);
    expect(ids("  ")).toHaveLength(ops.length);
  });

  it("presets the format that was typed", () => {
    expect(targetFrom(convert, "heic → jpeg")).toBe("jpg");
    expect(targetFrom(convert, "ảnh")).toBeNull();
    expect(targetFrom(merge, "pdf")).toBeNull();
  });

  it("starts with a format that fits the file", () => {
    expect(startFormat(convert, ["png"], "png")).toBe("jpg");
    expect(startFormat(convert, ["heic"], "png")).toBe("png");
    expect(startFormat(convert, ["png"], "webp")).toBe("webp");
    expect(startFormat(merge, ["pdf"], undefined)).toBeNull();
    const target = { enum: ["docx", "odt", "xlsx", "ods"], not_from: { docx: ["xlsx", "ods"], xlsx: ["docx", "odt"] } };
    const convertOffice = { ...office, params_schema: { properties: { target } } };
    expect(choicesFor(target, ["xlsx"])).toEqual(["xlsx", "ods"]);
    expect(choicesFor(target, ["docx", "xlsx"])).toEqual(target.enum); // nothing in common
    expect(startFormat(convertOffice, ["xlsx"], "docx")).toBe("ods");
    expect(startFormat(convertOffice, ["docx"], "docx")).toBe("odt");
  });

  it("leaves out options that do nothing", () => {
    const quality = { show_if: { target: ["jpg", "webp"] } };
    expect(isShown(quality, { target: "jpg" }, [])).toBe(true);
    expect(isShown(quality, { target: "png" }, [])).toBe(false);
    expect(isShown({ only_for: ["svg"] }, {}, ["png"])).toBe(false);
    expect(isShown({ only_for: ["svg"] }, {}, ["png", "svg"])).toBe(true);
  });

  it("keeps the groups in order and shows unknown ones last", () => {
    const extra = op("music.play", "Play", "Phát", [], []);
    expect(byGroup([extra, ...ops]).map(([g]) => g)).toEqual(["pdf", "office", "image", "cad", "music"]);
  });
});

describe("what is shown", () => {
  it("names the file types", () => {
    expect(fileTypes(office)).toBe("DOCX, XLSX → PDF");
    expect(fileTypes({ ...office, inputs: ["docx", "doc", "odt"], outputs: ["pdf", "txt", "rtf", "md"] })).toBe("DOCX, DOC +1 → PDF, TXT, RTF +1");
    expect(fileTypes(merge)).toBe("PDF");
    expect(fileTypes({ ...merge, inputs: [], outputs: ["zip"] })).toBe("");
  });

  it("names the result", () => {
    expect(resultLabel(convert, { target: "webp" })).toBe("WEBP");
    expect(resultLabel(merge, {})).toBe("PDF");
    expect(resultLabel(crop, {}, [{ extension: "png" }])).toBe("PNG");
  });

  it("puts short words in the middle of the board", () => {
    expect(spread("PDF", 5)).toBe(" PDF ");
    expect(spread("TAR.GZ", 5)).toBe("TAR.GZ");
    render(<Board from="HEIC" to="JPG" state="done" />);
    expect(screen.getByTestId("board")).toHaveAttribute("data-state", "done");
    expect(screen.getByTestId("board")).toHaveAttribute("data-from", "HEIC");
    expect(screen.getByTestId("board")).toHaveAttribute("data-to", "JPG");
    // Every place draws a letter that the lettering knows; only the empty ones are blank.
    const drawn = [...screen.getByTestId("board").querySelectorAll("path.letter")].map((p) => p.getAttribute("d"));
    expect(drawn.filter(Boolean)).toHaveLength(2 * "HEICJPG".length);
  });

  it("translates options and falls back to the original", () => {
    expect(term("vi", "Convert to")).toBe("Chuyển sang");
    expect(term("en", "Convert to")).toBe("Convert to");
    expect(term("vi", "Something new")).toBe("Something new");
    expect(choice("vi", "mode", "every_n")).toBe("Mỗi N trang");
    expect(choice("en", "target", "docx")).toBe("DOCX");
    expect(choice("en", "paper", "a4")).toBe("A4");
  });

  it("translates what the server says", () => {
    expect(say("en", "This archive is damaged.")).toBe("This archive is damaged.");
    expect(say("vi", "This archive is damaged.")).toBe("File nén bị hỏng.");
    expect(say("vi", "Page 12: low recognition confidence (61%). Check this page.")).toBe(
      "Trang 12: độ tin cậy nhận dạng thấp (61%). Hãy kiểm tra lại trang này.",
    );
    expect(say("vi", "a b.epub: This book could not be converted. It may be damaged or unsupported. (KeyError: 'x')")).toBe(
      "a b.epub: Không chuyển được sách này. File có thể bị hỏng hoặc không được hỗ trợ. (KeyError: 'x')",
    );
    expect(say("vi", "Please check: Page ranges, e.g. 1-3,4-6,7-; Convert to.")).toBe("Hãy kiểm tra lại: Các khoảng trang, ví dụ 1-3,4-6,7-; Chuyển sang.");
    expect(say("vi", "Request failed (502)")).toBe("Máy chủ không trả lời đúng (502).");
    expect(say("vi", "Something new: 5.")).toBe("Something new: 5.");
  });

  it("counts the minutes that are left", () => {
    const now = Date.parse("2026-12-24T10:00:00Z");
    expect(minutesLeft("2026-12-24T10:41:10Z", now)).toBe(42);
    expect(minutesLeft("2026-12-24T09:00:00Z", now)).toBe(0);
  });
});
