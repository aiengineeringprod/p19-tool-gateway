import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { join } from "node:path";

const apiKey = process.env.P19_API_KEY || process.env.P19_E2E_KEY || "";
const screenshots = process.env.P19_SCREENSHOT_DIR ||
  fileURLToPath(new URL("../../docs/screenshots", import.meta.url));

async function connect(page: import("@playwright/test").Page) {
  if (!apiKey) throw new Error("P19_API_KEY is required for end-to-end testing");
  await page.goto("/");
  await page.getByLabel("API key").fill(apiKey);
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByRole("button", { name: "Allowed read" })).toBeVisible();
}

test("an allowed read shows the ALLOW verdict on the request path", async ({ page }) => {
  await connect(page);
  await page.getByRole("button", { name: "Allowed read" }).click();
  await expect(page.getByRole("status").filter({ hasText: "ALLOW" })).toBeVisible();
  await expect(page.getByText("Succeeded in 1 attempt")).toBeVisible();
  await page.screenshot({ path: join(screenshots, "gateway-console-allow.png"), fullPage: true });
});

test("an unregistered tool is denied before execution", async ({ page }) => {
  await connect(page);
  await page.getByRole("button", { name: "Denied: unregistered tool" }).click();
  await expect(page.getByRole("status").filter({ hasText: "DENY" })).toBeVisible();
  await expect(page.getByText("TOOL_NOT_ALLOWED").first()).toBeVisible();
  await page.screenshot({ path: join(screenshots, "gateway-console-deny.png"), fullPage: true });
});

test("a write timeout is reported as unknown outcome, not success", async ({ page }) => {
  await connect(page);
  await page.getByRole("button", { name: "Write timeout: unknown outcome" }).click();
  await expect(page.getByText("Unknown outcome").first()).toBeVisible();
  await expect(page.getByText("do not blindly retry")).toBeVisible();
  await page.screenshot({ path: join(screenshots, "gateway-console-unknown-outcome.png"), fullPage: true });
});

test("knowledge base menus follow the standard order and quiz sits at the bottom", async ({ page }) => {
  await connect(page);
  const labels = await page.locator(".nav-item").allInnerTexts();
  const order = ["About this Project", "Code Explained", "Tools & Frameworks", "Term Glossary", "API Explorer", "Check My Understanding"];
  let cursor = 0;
  for (const label of order) {
    const found = labels.findIndex((text, index) => index >= cursor && text.includes(label));
    expect(found, label).toBeGreaterThanOrEqual(0);
    cursor = found + 1;
  }
  for (const [label, filename] of [
    ["About this Project", "knowledge-about.png"], ["Code Explained", "knowledge-code-explained.png"],
    ["Tools & Frameworks", "knowledge-tools.png"], ["Term Glossary", "knowledge-glossary.png"],
  ]) {
    await page.getByRole("button", { name: label, exact: true }).click();
    if (label === "Code Explained") await expect(page.locator(".source-code")).toContainText("def ");
    await page.screenshot({ path: join(screenshots, filename), fullPage: true });
  }
  await page.getByRole("button", { name: "Check My Understanding" }).click();
  await expect(page.getByRole("heading", { name: "Check My Understanding" })).toBeVisible();
  await expect(page.locator("article.question")).toHaveCount(7);
  for (let index = 0; index < 7; index += 1) {
    await page.locator("article.question").nth(index).getByRole("button").first().click();
  }
  await page.getByRole("button", { name: "Check all 7 answers" }).click();
  await expect(page.getByRole("status")).toContainText("/ 7 correct");
  await page.screenshot({ path: join(screenshots, "check-my-understanding.png"), fullPage: true });
});

test("API explorer lists operations from the live OpenAPI schema", async ({ page }) => {
  await connect(page);
  await page.getByRole("button", { name: "API Explorer" }).click();
  await expect(page.getByText("/api/v1/tool-calls").first()).toBeVisible();
  await page.screenshot({ path: join(screenshots, "api-explorer.png"), fullPage: true });
});

test("audit trail shows the events from the preset run", async ({ page }) => {
  await connect(page);
  await page.getByRole("button", { name: "Allowed read" }).click();
  await page.getByRole("button", { name: "Audit Trail" }).click();
  await expect(page.getByText("tool_call.completed").first()).toBeVisible();
  await page.screenshot({ path: join(screenshots, "audit-trail.png"), fullPage: true });
});

test("the layout has no horizontal scroll at phone width", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await connect(page);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);
  await page.screenshot({ path: join(screenshots, "mobile-gateway.png"), fullPage: true });
});
