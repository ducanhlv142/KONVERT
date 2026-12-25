import { expect, test, type Locator, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";

const fixture = path.join(__dirname, "fixtures", "sample-vi.pdf"); // 3 pages: "Trang n: <Vietnamese line>"

async function download(page: Page): Promise<Buffer> {
  const [dl] = await Promise.all([page.waitForEvent("download"), page.getByTestId("download").click()]);
  const chunks: Buffer[] = [];
  for await (const c of await dl.createReadStream()) chunks.push(c as Buffer);
  return Buffer.concat(chunks);
}

/** The picture has really arrived. Each one is drawn by a process of its own, which takes seconds on a busy machine. */
const loaded = (img: Locator) =>
  expect.poll(() => img.evaluate((i: HTMLImageElement) => i.naturalWidth), { timeout: 15_000 }).toBeGreaterThan(0);

/** Google cannot be used in a test, so only the server's answer about the account is replaced. */
const account = (page: Page, me: object) =>
  page.route("**/api/auth/me", (r) => r.fulfill({ json: { login_available: true, login_required: true, user: null, ...me } }));

test("sign-in page, its messages, and the signed-in header", async ({ page }) => {
  await account(page, {});
  await page.goto("/?login=not_allowed");
  await expect(page.getByTestId("google-login")).toHaveAttribute("href", "/api/auth/google/login");
  await expect(page.getByRole("alert").first()).toContainText("not allowed");
  await expect(page).toHaveURL(/\/$/); // the reason does not stay in the address
  await expect(page.getByTestId("file-input")).toHaveCount(0);

  await page.unroute("**/api/auth/me");
  await account(page, { user: { name: "Nguyễn Văn Ấn", email: "an@example.com", picture: "" } });
  await page.goto("/");
  await expect(page.getByText("Nguyễn Văn Ấn")).toBeVisible();
  await expect(page.getByTestId("file-input")).toHaveCount(1);
});

const pick = (page: Page, tool: string) => page.getByTestId(`tool-${tool}`).click();
const run = (page: Page) => page.getByRole("button", { name: /^(Run|Chạy)$/ }).click();
const done = (page: Page) => expect(page.getByTestId("job-status")).toContainText(/Done|Hoàn tất/, { timeout: 30_000 });

test("debug echo: upload -> job -> download byte-exact", async ({ page }) => {
  await page.goto("/");
  const content = "Xin chào, Việt Nam! ".repeat(1000);
  await page.getByTestId("file-input").setInputFiles({ name: "viet.txt", mimeType: "text/plain", buffer: Buffer.from(content) });
  await expect(page.getByText("viet.txt")).toBeVisible();
  await pick(page, "_debug.echo");
  await run(page);
  await done(page);
  expect((await download(page)).toString("utf-8")).toBe(content);
});

test("organize pages: reorder + delete, result has the right page count", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("file-input").setInputFiles(fixture);
  await expect(page.getByTestId("file-row")).toContainText("3 pages");
  await pick(page, "pdf.organize");

  const grid = page.getByTestId("page-grid");
  await expect(grid.locator("img")).toHaveCount(3);
  await loaded(grid.locator("img").first());

  await page.getByLabel("Move right").first().click(); // 2,1,3
  await page.getByLabel("Delete page").nth(2).click(); // 2,1
  await page.getByLabel("Rotate right").first().click();
  await expect(page.getByTestId("page-summary")).toContainText("2 / 3");
  await run(page);
  await done(page);

  const pdf = await download(page);
  expect(pdf.subarray(0, 5).toString()).toBe("%PDF-");
  await page.getByTestId("file-input").setInputFiles({ name: "result.pdf", mimeType: "application/pdf", buffer: pdf });
  await expect(page.getByTestId("file-row").nth(1)).toContainText("2 pages");
});

test("merge two PDFs, then the add-password form hides the password", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("file-input").setInputFiles([fixture]);
  await expect(page.getByTestId("file-row")).toHaveCount(1);
  await page.getByTestId("file-input").setInputFiles([fixture]);
  await expect(page.getByTestId("file-row")).toHaveCount(2);
  await pick(page, "pdf.merge");
  await run(page);
  await done(page);
  const merged = await download(page);
  await page.reload();
  await page.getByTestId("file-input").setInputFiles({ name: "merged.pdf", mimeType: "application/pdf", buffer: merged });
  await expect(page.getByTestId("file-row")).toContainText("6 pages");

  await pick(page, "pdf.protect");
  const pw = page.getByLabel("Password to open");
  await expect(pw).toHaveAttribute("type", "password");
  await pw.fill("bí-mật-123");
  await run(page);
  await done(page);
  const locked = await download(page);
  expect(locked.length).toBeGreaterThan(1000);
  expect(readFileSync(fixture).length).toBeGreaterThan(0);
  await page.reload();
  await page.getByTestId("file-input").setInputFiles({ name: "locked.pdf", mimeType: "application/pdf", buffer: locked });
  await expect(page.getByTestId("file-row")).toContainText("🔒");
});

// 1x1 PNGs are enough: the point is the batch flow (per-file results -> ZIP), not the pixels.
const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg==",
  "base64",
);

test("batch: convert several images to WebP and download a ZIP", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("file-input").setInputFiles([
    { name: "ảnh một.png", mimeType: "image/png", buffer: PNG },
    { name: "ảnh hai.png", mimeType: "image/png", buffer: PNG },
  ]);
  await expect(page.getByTestId("file-row")).toHaveCount(2);
  await loaded(page.getByTestId("file-row").first().locator("img"));
  await pick(page, "image.convert");
  await page.locator("label").filter({ hasText: /^WEBP$/ }).click();
  await expect(page.getByRole("radio", { name: "WEBP" })).toBeChecked();
  await run(page);
  await done(page);
  const zip = await download(page);
  expect(zip.subarray(0, 2).toString()).toBe("PK");
  const names = zip.toString("latin1");
  expect(names).toContain(".webp");
});

test("an upload can be stopped", async ({ page }) => {
  await page.goto("/");
  await page.route("**/api/uploads/*/chunks/*", () => {}); // never answered, like a very slow line
  const file = (name: string) => ({ name, mimeType: "text/plain", buffer: Buffer.from("Xin chào") });
  await page.getByTestId("file-input").setInputFiles([file("một.txt"), file("hai.txt")]);
  const stop = page.getByRole("button", { name: /^(Stop uploading|Dừng tải lên): / });
  await expect(stop).toHaveCount(2);
  await stop.last().click(); // still waiting for its turn
  await expect(stop).toHaveCount(1);
  const [gone] = await Promise.all([page.waitForResponse((r) => r.request().method() === "DELETE"), stop.click()]);
  expect(gone.status()).toBe(204);
  await expect(stop).toHaveCount(0);
  await expect(page.getByRole("alert").filter({ hasText: "txt" })).toHaveCount(0); // stopping is no error
  await page.unroute("**/api/uploads/*/chunks/*");
  await page.getByTestId("file-input").setInputFiles(file("ba.txt"));
  await expect(page.getByTestId("file-row")).toHaveCount(1);
});

test("only options that do something are shown, and required ones are asked for", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("file-input").setInputFiles(fixture);
  await pick(page, "pdf.split");
  const ranges = page.getByLabel(/^(Page ranges|Các khoảng trang)/);
  const mode = page.getByLabel(/^(Split by|Tách theo)$/);
  await expect(mode).toHaveValue("each_page");
  await expect(ranges).toHaveCount(0);
  await mode.selectOption("ranges");
  await expect(ranges).toHaveValue("1,2-");
  await run(page);
  await done(page); // "1" and "2-" of three pages

  await page.goto("/");
  await page.getByTestId("file-input").setInputFiles(fixture);
  await pick(page, "pdf.watermark");
  const text = page.getByLabel(/^(Text|Nội dung chữ)$/);
  await run(page);
  expect(await text.evaluate((i: HTMLInputElement) => i.validity.valueMissing && i === document.activeElement)).toBe(true);
  await expect(page.getByTestId("job-status")).toHaveCount(0);
  await text.fill("BẢN NHÁP");
  await run(page);
  await done(page);

  await page.goto("/");
  await page.getByTestId("file-input").setInputFiles({ name: "a.png", mimeType: "image/png", buffer: PNG });
  await pick(page, "image.convert");
  await expect(page.getByRole("radio", { name: "JPG" })).toBeChecked(); // the file is a PNG already
  await expect(page.getByLabel(/^(Quality|Chất lượng)/).first()).toBeVisible();
  await expect(page.getByLabel(/SVG/)).toHaveCount(0);
  await page.locator("label").filter({ hasText: /^BMP$/ }).click();
  await expect(page.getByLabel(/^(Quality|Chất lượng)/)).toHaveCount(0);
});

test("find a tool first, give the file later, see it in the recent results", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("tool-search").fill("png sang jpg"); // Vietnamese filler word, any language
  await pick(page, "image.convert");
  await expect(page.getByTestId("wanted")).toContainText("Convert image format");
  await page.getByTestId("file-input").setInputFiles({ name: "ảnh.png", mimeType: "image/png", buffer: PNG });
  await expect(page.getByRole("radio", { name: "JPG" })).toBeChecked(); // as typed in the search
  await run(page);
  await done(page);
  await expect(page.getByTestId("board")).toHaveAttribute("data-state", "done");

  await page.reload();
  const recent = page.getByTestId("history").getByRole("listitem").first();
  await expect(recent).toContainText("ảnh.jpg");
  await recent.getByRole("button", { name: "Delete now" }).click();
  await expect(page.getByText("ảnh.jpg")).toHaveCount(0);
});

test("choose the way on the board, then look at the result", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("route-heic-jpg")).toBeEnabled();
  await page.getByTestId("ask-from").click();
  await page.getByTestId("from-png").click();
  await expect(page.getByRole("heading", { name: "Turn PNG into what?" })).toBeVisible(); // the second question follows
  await page.getByTestId("into-webp").click();
  await expect(page.getByTestId("format-dialog")).toBeHidden();
  await expect(page.getByTestId("wanted")).toContainText("Convert image format");
  await expect(page.getByTestId("board")).toHaveAttribute("data-to", "WEBP");
  await page.getByTestId("file-input").setInputFiles({ name: "ảnh.png", mimeType: "image/png", buffer: PNG });
  await expect(page.getByRole("radio", { name: "WEBP" })).toBeChecked();
  await run(page);
  await done(page);
  await expect(page.getByTestId("look")).toHaveAttribute("data-look", "picture", { timeout: 15_000 });

  await page.getByRole("button", { name: "Another file" }).click();
  await page.getByTestId("route-vcf-xlsx").click();
  const card = "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Nguyễn Văn Ấn\r\nTEL:0901234567\r\nEND:VCARD\r\n";
  await page.getByTestId("file-input").setInputFiles({ name: "ds.vcf", mimeType: "text/vcard", buffer: Buffer.from(card) });
  await expect(page.getByRole("radio", { name: "XLSX" })).toBeChecked();
  await page.locator("label").filter({ hasText: /^CSV$/ }).click();
  await run(page);
  await done(page);
  await expect(page.getByTestId("look")).toContainText("Nguyễn Văn Ấn");
});

test("every format is in sight, found by the name of its program, and leads to its tools", async ({ page }) => {
  await page.goto("/");
  const wall = page.getByTestId("format-wall");
  await expect(wall.getByRole("button", { name: /^(PDF|DWG AutoCAD|HEIC iPhone|EPUB|ICS Calendar)$/ })).toHaveCount(5);
  expect(await wall.locator("[data-testid^=have-]").count()).toBeGreaterThan(130);

  // By keyboard: a program, then what it should become.
  await page.getByTestId("format-search").fill("autocad");
  await expect(wall.locator("[data-testid^=have-]")).toHaveCount(2);
  await page.keyboard.press("Enter");
  const dialog = page.getByTestId("format-dialog");
  await expect(dialog.getByRole("heading", { level: 2 })).toContainText("DWG");
  await dialog.getByTestId("into-pdf").focus();
  await page.keyboard.press("Enter");
  await expect(dialog).toBeHidden();
  const choose = page.getByRole("button", { name: "Choose a DWG file" });
  await expect(choose).toBeFocused();
  await expect(choose).toBeInViewport();
  await expect(page.getByTestId("board")).toHaveAttribute("data-from", "DWG");

  // The search goes first, then the question; another format can be asked for from there.
  await page.getByTestId("ask-from").click();
  await expect(page.getByTestId("dialog-search")).toBeFocused();
  await page.keyboard.type("kindle");
  await page.keyboard.press("Enter");
  await expect(dialog.getByRole("heading", { level: 2 })).toContainText("AZW3");
  await dialog.getByRole("button", { name: "Choose another kind of file" }).click();
  await expect(page.getByTestId("dialog-search")).toBeFocused();
  await page.keyboard.type("excel");
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("dialog-search")).toHaveValue("");
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(page.getByTestId("ask-from")).toBeFocused();

  // Tools that keep the kind of the file are offered there, too.
  await page.getByTestId("have-pdf").click();
  await dialog.getByTestId("do-pdf.merge").click();
  await expect(page.getByTestId("wanted")).toContainText("Merge PDFs");
  await expect.poll(() => page.evaluate(() => scrollY)).toBe(0);
});

test("press a format to turn the file into it; on a phone everything fits", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 740 });
  await page.goto("/");
  await expect(page.getByTestId("have-jpg")).toBeHidden(); // folded groups
  await page.getByRole("button", { name: /^Pictures/ }).click();
  await expect(page.getByTestId("have-jpg")).toBeVisible();
  await expect(page.getByRole("button", { name: /^PDF \d+$/ })).toBeVisible();
  await expect(page.getByTestId("tool-pdf.merge")).toBeHidden();
  await page.getByRole("button", { name: /^PDF \d+$/ }).click();
  await expect(page.getByTestId("tool-pdf.merge")).toBeVisible();
  const fits = () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
  expect(await fits()).toBe(true);
  await page.getByTestId("file-input").setInputFiles(fixture);
  await page.getByTestId("to-png").click();
  await expect(page.getByTestId("board")).toBeInViewport({ ratio: 1 }); // the page is back at its top
  await expect(page.locator("#main")).toBeFocused();
  expect(await fits()).toBe(true);
  await run(page);
  await done(page);
  await expect(page.getByRole("link", { name: /^Download: sample-vi_p00\d\.png$/ })).toHaveCount(3);
  expect(await fits()).toBe(true);
});

test("a job goes on after a reload and the list notices its end", async ({ page }) => {
  let asked = 0;
  const job = { id: "j".repeat(22), operation_id: "pdf.merge", message: "", error: null, fidelity: null, expires_at: new Date(Date.now() + 3_000_000).toISOString() };
  await page.route("**/api/jobs", (r) =>
    r.fulfill({ json: [++asked < 2 ? { ...job, status: "running", progress: 0.5, outputs: [] } : { ...job, status: "succeeded", progress: 1, outputs: ["ket-qua.pdf"] }] }),
  );
  await page.goto("/");
  const row = page.getByTestId("history").getByRole("listitem");
  await expect(row).toContainText("Processing");
  await expect(row).toContainText("ket-qua.pdf", { timeout: 10_000 });
  await expect(row).toContainText("Done");
  const calls = asked;
  await page.waitForTimeout(3500);
  expect(asked).toBe(calls); // nothing left to wait for
});

test("files can be dropped anywhere, but dragging a page is not a file", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("tool-image.convert")).toBeVisible(); // the page is ready
  const files = await page.evaluateHandle((data) => {
    const transfer = new DataTransfer();
    transfer.items.add(new File([Uint8Array.from(atob(data), (c) => c.charCodeAt(0))], "thả.png", { type: "image/png" }));
    return transfer;
  }, PNG.toString("base64"));
  await page.dispatchEvent("footer", "dragenter", { dataTransfer: files });
  await expect(page.getByText("Let go to upload")).toBeVisible();
  await page.dispatchEvent("footer", "drop", { dataTransfer: files });
  await expect(page.getByTestId("file-row")).toContainText("thả.png");
  await expect(page.getByText("Let go to upload")).toHaveCount(0);

  await page.dispatchEvent("header", "dragstart");
  await page.dispatchEvent("footer", "drop", { dataTransfer: files });
  await page.dispatchEvent("header", "dragend");
  await page.dispatchEvent("footer", "drop", { dataTransfer: files });
  await expect(page.getByTestId("file-row")).toHaveCount(2); // not three
});

test("theme and language are remembered", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
  await page.goto("/");
  await page.getByRole("button", { name: "Dark mode" }).click();
  await page.getByRole("button", { name: "Chuyển sang tiếng Việt" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("định dạng");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.locator("html")).toHaveAttribute("lang", "vi");
  await expect(page.getByRole("button", { name: "Giao diện sáng" })).toBeVisible();
});
