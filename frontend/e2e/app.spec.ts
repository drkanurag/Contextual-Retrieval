import { test, expect } from "@playwright/test";

test.describe("Contextual Retrieval E2E smoke", () => {
  test("landing page loads and links to explorer", async ({ page }) => {
    await page.goto("/");
    await expect(
      page.getByRole("heading", { name: /Answers that understand the context/i })
    ).toBeVisible();
    await page.getByRole("link", { name: /Explore the platform/i }).click();
    await expect(page).toHaveURL(/\/explorer/);
  });

  test("public context explorer runs live backend comparison", async ({ page }) => {
    await page.goto("/explorer");
    await page.getByRole("button", { name: /Compare Live/i }).click();
    await expect(page.getByText(/Why this result\?/i)).toBeVisible();
    await expect(page.getByText(/Traditional Hybrid/i)).toBeVisible();
  });

  test("unauthenticated access to workspace redirects to login", async ({ page }) => {
    await page.goto("/workspace");
    await expect(page).toHaveURL(/\/login/);
  });
});
