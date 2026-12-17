import { expect, type Page, test } from "@playwright/test";

const shot = (page: Page, name: string) =>
  page.screenshot({ path: `test-results/${name}.png`, fullPage: true });

test("sign in, work with documents, look at activity, sign out", async ({ page }) => {
  await page.goto("/documents");
  await expect(page.getByRole("link", { name: "Sign in" })).toBeVisible();
  await shot(page, "01-sign-in");

  // The sign-in link carries the page we wanted, and we land back on it.
  await page.getByRole("link", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Documents" })).toBeVisible();
  await expect(page).toHaveURL(/\/documents$/);
  await expect(page.getByRole("row", { name: /Eng retro/ })).toBeVisible();
  // Someone else's document has no action menu.
  await expect(page.getByRole("row", { name: /Eng retro/ }).getByRole("button")).toHaveCount(0);
  await shot(page, "02-documents");

  await page.getByRole("button", { name: "New document" }).click();
  await page.getByLabel("Title").fill("Launch plan");
  await page.getByLabel("Body").fill("Steps.");
  await page.getByLabel("Group").selectOption({ label: "eng" });
  await shot(page, "03-create-dialog");
  await page.getByRole("button", { name: "Create document" }).click();
  await expect(page.getByText("Document created")).toBeVisible();
  await expect(page.getByRole("row").nth(1)).toContainText("Launch plan");

  await page.getByRole("searchbox", { name: "Search documents" }).fill("launch");
  await expect(page.getByRole("row", { name: /Eng retro/ })).toHaveCount(0);
  await expect(page.getByRole("row", { name: /Launch plan/ })).toBeVisible();

  await page.getByRole("button", { name: "Actions for Launch plan" }).click();
  await page.getByRole("menuitem", { name: "Edit" }).click();
  await page.getByLabel("Title").fill("Launch plan v2");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("row", { name: /Launch plan v2/ })).toBeVisible();

  await page.getByRole("button", { name: "Actions for Launch plan v2" }).click();
  await page.getByRole("menuitem", { name: "Delete" }).click();
  await shot(page, "04-delete-confirm");
  await page.getByRole("button", { name: "Delete", exact: true }).click();
  await expect(page.getByText("Document deleted")).toBeVisible();
  await expect(page.getByRole("row", { name: /Launch plan v2/ })).toHaveCount(0);

  await page.getByRole("link", { name: "Activity" }).click();
  await page.getByLabel("Trace ID").fill("trc_demo_one");
  await page.getByRole("button", { name: "Look up" }).click();
  await expect(page.getByRole("list", { name: "Events" }).getByRole("listitem")).toHaveCount(6);
  await expect(page).toHaveURL(/trace=trc_demo_one/);
  await shot(page, "05-activity");

  await page.getByRole("link", { name: "Overview" }).click();
  await expect(page.getByRole("region", { name: "Groups summary" })).toContainText("sales");
  await page.getByRole("button", { name: "Toggle theme" }).click();
  await expect(page.locator("html")).toHaveClass(/dark/);
  await shot(page, "06-overview-dark");
  await page.reload();
  await expect(page.locator("html")).toHaveClass(/dark/);

  await page.getByRole("button", { name: "Account menu" }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page.getByRole("link", { name: "Sign in" })).toBeVisible();
  // The session is really gone server-side, not just hidden.
  await page.reload();
  await expect(page.getByRole("link", { name: "Sign in" })).toBeVisible();
});

test("on a phone the navigation lives in a drawer", async ({ browser }) => {
  const context = await browser.newContext({
    viewport: { width: 390, height: 800 },
    isMobile: true,
    hasTouch: true,
  });
  const page = await context.newPage();
  await page.goto("/");
  await page.getByRole("link", { name: "Sign in" }).click();
  await expect(page.getByRole("button", { name: "Open menu" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Main" })).toBeHidden();
  await page.getByRole("button", { name: "Open menu" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.waitForTimeout(500); // let the slide-in animation finish before the screenshot
  await shot(page, "07-mobile-drawer");
  await page.getByRole("dialog").getByRole("link", { name: "Documents" }).click();
  await expect(page.getByRole("heading", { name: "Documents" })).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await context.close();
});
