import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";

const fixture = path.join(__dirname, "fixtures", "sample-vi.pdf"); // 3 pages: "Trang n: <Vietnamese line>"

async function download(page: Page): Promise<Buffer> {
  const [dl] = await Promise.all([page.waitForEvent("download"), page.getByTestId("download").click()]);
  const chunks: Buffer[] = [];
  for await (const c of await dl.createReadStream()) chunks.push(c as Buffer);
  return Buffer.concat(chunks);
}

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
  await expect(grid.locator("img").first()).toHaveJSProperty("complete", true); // thumbnail really loaded
  await expect.poll(() => grid.locator("img").first().evaluate((i: HTMLImageElement) => i.naturalWidth)).toBeGreaterThan(0);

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
  await expect.poll(() => page.getByTestId("file-row").first().locator("img").evaluate((i: HTMLImageElement) => i.naturalWidth)).toBeGreaterThan(0);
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
