import { expect, test } from "@playwright/test";

const apiKey = process.env.P19_E2E_KEY || "";

async function connect(page: import("@playwright/test").Page) {
  await page.goto("/");
  await page.getByLabel("API key").fill(apiKey);
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByRole("button", { name: "Allowed read" })).toBeVisible();
}

test.skip(!apiKey, "Set P19_E2E_KEY to the operator API key from .env");

test("an allowed read shows the ALLOW verdict on the request path", async ({ page }) => {
  await connect(page);
  await page.getByRole("button", { name: "Allowed read" }).click();
  await expect(page.getByRole("status").filter({ hasText: "ALLOW" })).toBeVisible();
  await expect(page.getByText("Succeeded in 1 attempt")).toBeVisible();
});

test("an unregistered tool is denied before execution", async ({ page }) => {
  await connect(page);
  await page.getByRole("button", { name: "Denied: unregistered tool" }).click();
  await expect(page.getByRole("status").filter({ hasText: "DENY" })).toBeVisible();
  await expect(page.getByText("TOOL_NOT_ALLOWED").first()).toBeVisible();
});

test("a write timeout is reported as unknown outcome, not success", async ({ page }) => {
  await connect(page);
  await page.getByRole("button", { name: "Write timeout: unknown outcome" }).click();
  await expect(page.getByText("Unknown outcome").first()).toBeVisible();
  await expect(page.getByText("do not blindly retry")).toBeVisible();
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
  await page.getByRole("button", { name: "Check My Understanding" }).click();
  await expect(page.getByRole("heading", { name: "Check My Understanding" })).toBeVisible();
});

test("API explorer lists operations from the live OpenAPI schema", async ({ page }) => {
  await connect(page);
  await page.getByRole("button", { name: "API Explorer" }).click();
  await expect(page.getByText("/api/v1/tool-calls").first()).toBeVisible();
});

test("audit trail shows the events from the preset run", async ({ page }) => {
  await connect(page);
  await page.getByRole("button", { name: "Allowed read" }).click();
  await page.getByRole("button", { name: "Audit Trail" }).click();
  await expect(page.getByText("tool_call.completed").first()).toBeVisible();
});

test("the layout has no horizontal scroll at phone width", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await connect(page);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);
});
