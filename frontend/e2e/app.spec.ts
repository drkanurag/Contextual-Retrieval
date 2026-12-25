import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

test.describe("Contextual Retrieval E2E & Accessibility", () => {
  test("landing page loads, links to explorer, and has no serious axe violations", async ({ page }) => {
    await page.goto("/");
    await expect(
      page.getByRole("heading", { name: /Answers that understand the context/i })
    ).toBeVisible();
    const axe = await new AxeBuilder({ page }).analyze();
    const serious = axe.violations.filter((v) => v.impact === "critical" || v.impact === "serious");
    expect(serious).toEqual([]);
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

  test("mobile viewport renders landing navigation cleanly", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/");
    await expect(
      page.getByRole("heading", { name: /Answers that understand the context/i })
    ).toBeVisible();
    const hasHorizontalOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1
    );
    expect(hasHorizontalOverflow).toBe(false);
  });

  test("respects prefers-reduced-motion media query and disables CSS animations", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto("/");
    const result = await page.evaluate(() => {
      const matches = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      const animations = document.getAnimations({ subtree: true });
      const activeLongAnimations = animations.filter((a) => {
        const timing = a.effect?.getComputedTiming();
        return typeof timing?.duration === "number" && timing.duration > 50;
      }).length;
      return { matches, activeLongAnimations };
    });
    expect(result.matches).toBe(true);
    expect(result.activeLongAnimations).toBe(0);
  });
});
