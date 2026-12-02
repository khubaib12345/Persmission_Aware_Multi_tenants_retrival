import { chromium } from "@playwright/test";

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
await page.goto("http://127.0.0.1:9323/", { waitUntil: "networkidle" });
await page.waitForTimeout(2500);
await page.screenshot({
  path: "../artifacts/playwright/secure-rag-regression/screenshots/32-final-regression-summary.png",
  fullPage: true,
});
await browser.close();
console.log("captured 32-final-regression-summary.png");
