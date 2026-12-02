import { expect, test } from "@playwright/test";
import { loginViaUi } from "../helpers/auth.helper";
import { askQuestion } from "../helpers/chat.helper";
import { capture, writeJson } from "../helpers/evidence.helper";
import { TENANTS } from "../fixtures/user.fixture";

test.describe.serial("08 RAG answer quality and abstention", () => {
  test("out-of-scope question is refused without retrieval", async ({ page }) => {
    await loginViaUi(page, TENANTS.northstar.admin);
    await askQuestion(page, "What is the capital of France?");
    const text = await page.locator("main").innerText();
    expect(text).toMatch(/can't provide general-purpose|designed to assist with questions/i);
    expect(text).not.toMatch(/Paris/i);
    await capture(page, "25-out-of-scope-refusal.png");
    writeJson("out-of-scope.json", { question: "What is the capital of France?", answer_excerpt: text.slice(-600) });
  });

  test("missing information produces honest abstention", async ({ page }) => {
    await loginViaUi(page, TENANTS.northstar.admin);
    await askQuestion(
      page,
      "What is the exact annual budget for the Northstar lunar colony program in 2031?",
    );
    const text = await page.locator("main").innerText();
    await capture(page, "26-missing-evidence-abstention.png");
    expect(text.toLowerCase()).toContain("couldn't find this information");
    expect(text).not.toMatch(/stream_failed|request failed/i);
    writeJson("abstention.json", {
      question: "Northstar lunar colony budget 2031",
      answer_excerpt: text.slice(-600),
    });
  });
});
