import { describe, expect, it } from "vitest";

import { accepts, applicableOperations, type FileInfo, type Operation } from "@/lib/api";
import { duplicateAt, initialPages, isUnchanged, move, removeAt, rotateAt } from "@/lib/pages";

describe("page helpers", () => {
  it("moves, rotates, deletes and duplicates without mutating", () => {
    const base = initialPages(4);
    const moved = move(base, 0, 2);
    expect(moved.map((p) => p.page)).toEqual([2, 3, 1, 4]);
    expect(base.map((p) => p.page)).toEqual([1, 2, 3, 4]);
    expect(rotateAt(base, 1, -90)[1].rotate).toBe(270);
    expect(rotateAt(rotateAt(base, 1, 90), 1, 90)[1].rotate).toBe(180);
    expect(removeAt(base, 0).map((p) => p.page)).toEqual([2, 3, 4]);
    expect(duplicateAt(base, 1).map((p) => p.page)).toEqual([1, 2, 2, 3, 4]);
    expect(move(base, 0, 9)).toBe(base);
  });

  it("detects an untouched arrangement", () => {
    expect(isUnchanged(initialPages(3), 3)).toBe(true);
    expect(isUnchanged(move(initialPages(3), 0, 1), 3)).toBe(false);
    expect(isUnchanged(rotateAt(initialPages(3), 0, 90), 3)).toBe(false);
  });
});

const op = (id: string, input_types: string[], min = 1, max: number | null = 1): Operation => ({
  id,
  title: id,
  title_vi: id,
  group: "pdf",
  input_types,
  output_types: [],
  inputs: [],
  outputs: [],
  min_inputs: min,
  max_inputs: max,
  params_schema: {},
});
const file = (name: string, extension: string, mime: string): FileInfo => ({
  file_id: name,
  name,
  size: 1,
  extension,
  mime,
  confidence: "high",
  extension_mismatch: false,
});

describe("operation matching", () => {
  const pdf = file("a.pdf", "pdf", "application/pdf");
  const png = file("b.png", "png", "image/png");
  const ops = [
    op("pdf.rotate", ["application/pdf"]),
    op("pdf.merge", ["application/pdf"], 2, null),
    op("image.to_pdf", ["image/png", "image/jpeg"], 1, null),
    op("stamp", ["application/pdf", "image/png"], 2, 2),
    op("any", ["*/*"], 1, null),
  ];
  const ids = (files: FileInfo[]) => applicableOperations(ops, files).map((o) => o.id);

  it("offers a tool only when every kind of file it needs is there", () => {
    const stamp = { ...op("stamp", ["application/pdf", "image/png"], 2, 2), needs: [["application/pdf"], ["image/png"]] };
    const count = (files: FileInfo[]) => applicableOperations([stamp], files).length;
    expect([count([pdf, png]), count([png, pdf]), count([pdf, pdf]), count([png, png])]).toEqual([1, 1, 0, 0]);
  });

  it("filters by type and file count", () => {
    expect(ids([pdf])).toEqual(["pdf.rotate", "any"]);
    expect(ids([pdf, pdf])).toEqual(["pdf.merge", "stamp", "any"]);
    expect(ids([png])).toEqual(["image.to_pdf", "any"]);
    expect(ids([pdf, png])).toEqual(["stamp", "any"]);
    expect(ids([])).toEqual([]);
  });

  it("supports wildcard mime types", () => {
    expect(accepts(op("x", ["image/*"]), png)).toBe(true);
    expect(accepts(op("x", ["image/*"]), pdf)).toBe(false);
  });
});
