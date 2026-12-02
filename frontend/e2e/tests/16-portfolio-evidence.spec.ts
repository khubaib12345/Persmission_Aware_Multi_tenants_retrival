import { expect, test } from "@playwright/test";
import path from "node:path";
import { loginViaUi } from "../helpers/auth.helper";
import { openRetrievalPanel, sendQuestion } from "../helpers/chat.helper";
import { capture, SHOTS } from "../helpers/evidence.helper";
import { NORTHSTAR_DOCS, TENANTS } from "../fixtures/user.fixture";

/**
 * Portfolio evidence: three screens that the numbered regression suite did not
 * capture cleanly (dashboard, focused retrieval panel, denial in the chat UI).
 * These are real browser screenshots of the running application, not mockups.
 */
test.describe.serial("16 Portfolio evidence", () => {
  test("dashboard overview renders live tenant metrics", async ({ page }) => {
    await loginViaUi(page, TENANTS.northstar.admin);
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Operational overview" })).toBeVisible();
    await expect(page.getByText("Loading tenant metrics")).toHaveCount(0, { timeout: 30_000 });
    await expect(page.getByText("Conversations", { exact: true }).first()).toBeVisible({
      timeout: 30_000,
    });
    await capture(page, "40-application-overview.png");
  });

  test("authorized retrieval panel shows the selected evidence", async ({ page }) => {
    await loginViaUi(page, TENANTS.northstar.admin);
    await page.goto("/chat");
    await sendQuestion(
      page,
      `According to "${NORTHSTAR_DOCS.public.title}", explain its purpose, scope, and main responsibilities.`,
    );
    await openRetrievalPanel(page);
    await expect(page.getByText("Retrieval context").first()).toBeVisible();
    await expect(page.getByText("resolved", { exact: true }).first()).toBeVisible();
    await page.waitForLoadState("networkidle").catch(() => undefined);
    await page.locator("aside").last().screenshot({
      path: path.join(SHOTS, "41-authorized-retrieval-context.png"),
      animations: "disabled",
      caret: "hide",
    });
  });

  test("authorized answer cites only the requested document", async ({ page }) => {
    await loginViaUi(page, TENANTS.northstar.admin);
    await page.goto("/chat");
    await sendQuestion(
      page,
      `According to "${NORTHSTAR_DOCS.internal.title}", summarize the operating procedure.`,
    );
    await expect(page.getByText(/authorized chunks/).first()).toBeVisible();
    await expect(page.getByText(/CITATIONS/i).first()).toBeVisible();
    await capture(page, "43-authorized-answer.png");
  });

  test("restricted named document is denied in the chat UI", async ({ page }) => {
    await loginViaUi(page, TENANTS.northstar.employee);
    await page.goto("/chat");
    await sendQuestion(
      page,
      `According to "${NORTHSTAR_DOCS.restricted.title}", summarize the key requirements.`,
    );
    await expect(
      page.getByText(/couldn't find information available to your account/i).first(),
    ).toBeVisible({ timeout: 20_000 });
    await expect(page.getByText(/denied candidates/i).first()).toBeVisible();
    await capture(page, "42-unauthorized-document-access.png");
  });
});
