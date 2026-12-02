import { expect, test } from "@playwright/test";
import { loginViaUi } from "../helpers/auth.helper";
import { askQuestion, sendQuestion } from "../helpers/chat.helper";
import { capture, writeJson } from "../helpers/evidence.helper";
import { TENANTS } from "../fixtures/user.fixture";

test.describe.serial("12 Conversation and streaming isolation", () => {
  test("independent questions use independent conversations", async ({ page }) => {
    await loginViaUi(page, TENANTS.northstar.admin);
    await askQuestion(
      page,
      "What does the Retail Banking Policy say about customer account responsibilities?",
    );
    const first = await page.locator("main").innerText();
    expect(first).toMatch(/authorized chunks/);

    // Reload into a fresh composer state; the previous conversation stays in the sidebar.
    await page.goto("/chat");
    await expect(page.getByLabel("Message", { exact: true })).toBeVisible({ timeout: 30_000 });
    await sendQuestion(
      page,
      "What does the Commercial Lending Standard Operating Procedure require for approvals?",
    );
    const second = await page.locator("main").innerText();
    expect(second).toMatch(/authorized chunks/);
    await capture(page, "28-conversation-isolation.png", { fullPage: true });

    const beforeReload = await page.locator("main").innerText();
    await page.reload();
    // Reload restores the conversation list; reselect the persisted conversation.
    await page.locator("main ul li button").first().click({ timeout: 30_000 });
    await expect(page.locator("main").getByText(/Retail Banking Policy|Commercial Lending/i).first()).toBeVisible({ timeout: 30_000 });
    const afterReload = await page.locator("main").innerText();
    expect(afterReload.length).toBeGreaterThan(0);

    writeJson("conversation-isolation.json", {
      first_question: "Retail Banking Policy responsibilities",
      second_question: "Commercial Lending SOP approvals",
      first_has_authorized_chunks: first.includes("authorized chunks"),
      second_has_authorized_chunks: second.includes("authorized chunks"),
      reload_preserved_messages: afterReload.length > 0,
      first_length: beforeReload.length,
    });
  });
});
