import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

test.describe("Contextual Retrieval E2E & Accessibility", () => {
  test("landing page loads, links to explorer, and has no serious axe violations", async ({ page }) => {
    await page.goto("/");
    await expect(
      page.getByRole("heading", { name: /Answers that understand the context/i })
    ).toBeVisible();
    const benchmarkRegion = page.getByRole("region", {
      name: "Retrieval benchmark comparison results",
    });
    await expect(benchmarkRegion).toBeVisible();
    await benchmarkRegion.focus();
    await expect(benchmarkRegion).toBeFocused();
    const axe = await new AxeBuilder({ page }).analyze();
    const serious = axe.violations.filter((v) => v.impact === "critical" || v.impact === "serious");
    expect(serious).toEqual([]);
    await page.getByRole("link", { name: /Explore the platform/i }).click();
    await expect(page).toHaveURL(/\/explorer/);
  });

  test("public context explorer runs live backend comparison and tracks selection per mode", async ({ page }) => {
    await page.goto("/explorer");
    const responsePromise = page.waitForResponse(
      (r) => r.url().includes("/api/v1/demo/compare") && r.request().method() === "POST"
    );
    await page.getByRole("button", { name: /Compare Live/i }).click();
    const response = await responsePromise;
    expect(response.status()).toBe(200);

    await expect(
      page.getByRole("heading", { name: "Traditional Hybrid", exact: true })
    ).toBeVisible();
    await expect(
      page.getByRole("heading", { name: "Contextual Hybrid + Rerank", exact: true })
    ).toBeVisible();
    await expect(page.getByRole("heading", { name: "Why this result?", exact: true })).toBeVisible();

    const tradRegion = page.getByRole("region", { name: "Traditional Hybrid results" });
    const tradCards = tradRegion.getByRole("button");
    expect(await tradCards.count()).toBeGreaterThan(0);
    await tradCards.first().click();
    await expect(tradCards.first()).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByText(/Traditional Hybrid · Rank #1/i)).toBeVisible();

    const axe = await new AxeBuilder({ page }).analyze();
    const serious = axe.violations.filter((v) => v.impact === "critical" || v.impact === "serious");
    expect(serious).toEqual([]);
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
