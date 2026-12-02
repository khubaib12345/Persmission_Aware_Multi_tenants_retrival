import { expect, type Page } from "@playwright/test";

/**
 * Send a question through the real streaming composer and wait for completion.
 * Ollama on CPU can take up to ~90s, so the caller's test timeout must allow it.
 */
export async function askQuestion(page: Page, question: string, timeout = 150_000) {
  await page.goto("/chat");
  await sendQuestion(page, question, timeout);
}

export async function sendQuestion(page: Page, question: string, timeout = 150_000) {
  const composer = page.getByLabel("Message", { exact: true });
  await expect(composer).toBeVisible({ timeout: 20_000 });
  await composer.fill(question);
  await page.getByLabel("Send message").click();

  // Streaming replaces the send control with a Stop button.
  const stop = page.getByLabel("Stop generation");
  await expect(stop).toBeVisible({ timeout: 20_000 }).catch(() => undefined);
  await expect(stop).toHaveCount(0, { timeout });
  await expect(page.getByLabel("Send message")).toBeVisible({ timeout: 20_000 });
  // Wait for the persisted assistant message to render (not the transient stream copy).
  await expect(page.locator("main").getByText(/authorized chunks/).first()).toBeVisible({
    timeout: 20_000,
  });
}

export async function newConversation(page: Page) {
  await page.goto("/chat");
  const button = page.getByRole("button", { name: /new conversation/i });
  if (await button.isVisible().catch(() => false)) await button.click();
  await expect(page.getByLabel("Message", { exact: true })).toBeVisible();
}

export async function openRetrievalPanel(page: Page) {
  const show = page.getByLabel("Show retrieval panel");
  if (await show.isVisible().catch(() => false)) await show.click();
  await expect(page.getByText("Retrieval context")).toBeVisible();
}

export async function waitForAssistantText(page: Page, pattern: RegExp, timeout = 150_000) {
  await expect(page.locator("main").getByText(pattern).first()).toBeVisible({ timeout });
}

/** Parse the real server-sent event stream captured from the browser response. */
export function parseSseEvents(body: string): Array<{ event: string; data: any }> {
  return body
    .split("\n\n")
    .map((block) => {
      const event = block
        .split("\n")
        .find((line) => line.startsWith("event: "))
        ?.slice(7)
        .trim();
      const data = block
        .split("\n")
        .filter((line) => line.startsWith("data: "))
        .map((line) => line.slice(6))
        .join("\n");
      if (!event || !data) return null;
      return { event, data: JSON.parse(data) };
    })
    .filter((item): item is { event: string; data: any } => item !== null);
}
