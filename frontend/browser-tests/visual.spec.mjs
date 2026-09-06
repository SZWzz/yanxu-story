import { test, expect } from "@playwright/test";

const modes = [
  { name: "light", colorScheme: "light", reducedMotion: "no-preference", forcedColors: "none", width: 1440, height: 900 },
  { name: "dark", colorScheme: "dark", reducedMotion: "no-preference", forcedColors: "none", width: 1440, height: 900 },
  { name: "reduced-motion", colorScheme: "light", reducedMotion: "reduce", forcedColors: "none", width: 390, height: 844 },
  { name: "high-contrast", colorScheme: "light", reducedMotion: "reduce", forcedColors: "active", width: 390, height: 844 },
];

test("the narrative surface uses a calm top rule instead of a side stripe", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?demo=1");
  const styles = await page.locator("#narrative-director").evaluate((element) => {
    const computed = getComputedStyle(element);
    return { borderLeftWidth: computed.borderLeftWidth, borderTopWidth: computed.borderTopWidth };
  });
  expect(styles.borderLeftWidth).toBe("1px");
  expect(styles.borderTopWidth).toBe("2px");
});

for (const mode of modes) {
  test(`the workspace remains readable in ${mode.name} mode`, async ({ browser }, testInfo) => {
    const context = await browser.newContext({
      colorScheme: mode.colorScheme,
      reducedMotion: mode.reducedMotion,
      forcedColors: mode.forcedColors,
      viewport: { width: mode.width, height: mode.height },
    });
    const page = await context.newPage();
    try {
      await page.goto("http://127.0.0.1:4173/?demo=1");
      await expect(page.locator("#editor")).toBeEnabled();
      const metrics = await page.evaluate(() => {
        const editor = document.querySelector("#editor");
        const topbar = document.querySelector("#topbar");
        const computedEditor = getComputedStyle(editor);
        const computedTopbar = getComputedStyle(topbar);
        return {
          scrollWidth: document.documentElement.scrollWidth,
          viewportWidth: window.innerWidth,
          editorColor: computedEditor.color,
          editorBackground: computedEditor.backgroundColor,
          topbarBackdrop: computedTopbar.backdropFilter,
          topbarShadow: computedTopbar.boxShadow,
          transitionSeconds: computedTopbar.transitionDuration.endsWith("ms")
            ? Number.parseFloat(computedTopbar.transitionDuration) / 1000
            : Number.parseFloat(computedTopbar.transitionDuration),
        };
      });
      expect(metrics.scrollWidth).toBeLessThanOrEqual(metrics.viewportWidth);
      expect(metrics.editorColor).not.toBe("rgba(0, 0, 0, 0)");
      expect(metrics.editorBackground).not.toBe("rgba(0, 0, 0, 0)");
      if (mode.forcedColors === "active") {
        expect(metrics.topbarBackdrop).toBe("none");
        expect(metrics.topbarShadow).toBe("none");
      }
      if (mode.reducedMotion === "reduce") {
        expect(metrics.transitionSeconds).toBeLessThanOrEqual(0.001);
      }
      await page.screenshot({ path: testInfo.outputPath(`workspace-${mode.name}.png`), fullPage: true });
    } finally {
      await context.close();
    }
  });
}
