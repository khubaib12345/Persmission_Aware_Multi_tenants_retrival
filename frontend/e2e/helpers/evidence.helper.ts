import { expect, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const EVIDENCE_ROOT = fileURLToPath(
  new URL("../../../artifacts/playwright/secure-rag-regression", import.meta.url),
);
export const SHOTS = path.join(EVIDENCE_ROOT, "screenshots");
export const REPORTS = path.join(EVIDENCE_ROOT, "reports");

fs.mkdirSync(SHOTS, { recursive: true });
fs.mkdirSync(REPORTS, { recursive: true });

/** Capture a genuine browser screenshot with a stable evidence filename. */
export async function capture(
  page: Page,
  filename: string,
  options: { fullPage?: boolean } = {},
) {
  await page.waitForLoadState("networkidle").catch(() => undefined);
  await page.screenshot({
    path: path.join(SHOTS, filename),
    fullPage: options.fullPage ?? false,
    animations: "disabled",
    caret: "hide",
  });
}

export function writeJson(name: string, value: unknown) {
  fs.writeFileSync(path.join(REPORTS, name), JSON.stringify(value, null, 2));
}

export function readJson<T = unknown>(name: string): T | null {
  const file = path.join(REPORTS, name);
  if (!fs.existsSync(file)) return null;
  return JSON.parse(fs.readFileSync(file, "utf8")) as T;
}

export async function expectVisibleText(page: Page, text: string | RegExp) {
  await expect(page.getByText(text).first()).toBeVisible();
}
