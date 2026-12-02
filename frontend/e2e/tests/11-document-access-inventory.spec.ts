import { expect, test } from "@playwright/test";
import { loginViaUi } from "../helpers/auth.helper";
import { capture, writeJson } from "../helpers/evidence.helper";
import { NORTHSTAR_DOCS, TENANTS } from "../fixtures/user.fixture";

test.describe.serial("11 Document access inventory", () => {
  test("administrator can inspect document-to-user and user-to-document access", async ({
    page,
  }) => {
    await loginViaUi(page, TENANTS.northstar.admin);
    await page.goto("/audit");
    await page.getByRole("button", { name: /document access inventory/i }).click();

    const documentSelect = page.getByLabel("Select document");
    await expect(documentSelect).toBeVisible();
    await documentSelect.selectOption({ index: 1 });
    const selectedDocumentLabel =
      (await documentSelect.locator("option:checked").innerText()) || NORTHSTAR_DOCS.confidential.title;
    await expect(page.getByRole("table")).toBeVisible({ timeout: 30_000 });
    await expect(page.getByText("Effective reason").or(page.getByText("Reason"))).toBeVisible();
    await capture(page, "16-document-access-inventory.png", { fullPage: true });

    await page.getByRole("button", { name: /user .* documents/i }).click();
    const userSelect = page.getByLabel("Select user");
    await expect(userSelect).toBeVisible();
    const options = await userSelect.locator("option").count();
    expect(options).toBeGreaterThan(1);
    await userSelect.selectOption({ index: 1 });
    await expect(page.getByRole("table")).toBeVisible({ timeout: 30_000 });
    await capture(page, "17-user-document-access.png", { fullPage: true });

    writeJson("inventory.json", {
      document: selectedDocumentLabel,
      document_view: true,
      user_view: true,
      user_options: options,
    });
  });
});
