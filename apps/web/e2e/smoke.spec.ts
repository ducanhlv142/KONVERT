import { expect, test } from "@playwright/test";

test("upload -> echo job -> download", async ({ page }) => {
  await page.goto("/");
  const content = "Xin chào, Việt Nam! ".repeat(1000);
  await page.getByTestId("file-input").setInputFiles({
    name: "viet.txt",
    mimeType: "text/plain",
    buffer: Buffer.from(content),
  });
  await expect(page.getByText("viet.txt")).toBeVisible();
  await page.getByRole("button", { name: /^(Run|Chạy)$/ }).click();
  await expect(page.getByTestId("job-status")).toContainText(/Done|Hoàn tất/, { timeout: 30_000 });

  const [download] = await Promise.all([page.waitForEvent("download"), page.getByTestId("download").click()]);
  expect(download.suggestedFilename()).toBe("echo_viet.txt");
  const stream = await download.createReadStream();
  const chunks: Buffer[] = [];
  for await (const c of stream) chunks.push(c as Buffer);
  expect(Buffer.concat(chunks).toString("utf-8")).toBe(content);
});
