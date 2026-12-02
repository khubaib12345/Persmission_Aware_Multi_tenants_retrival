import { expect, test } from "@playwright/test";
import { loginViaUi, logoutViaUi } from "../helpers/auth.helper";
import { capture } from "../helpers/evidence.helper";
import { SUSPENDED_USER, TENANTS } from "../fixtures/user.fixture";

test.describe.serial("02 Authentication and organization access", () => {
  test("admin signs in through the real login form", async ({ page }) => {
    await loginViaUi(page, TENANTS.northstar.admin);
    await expect(page.getByText("Test User 1-009").first()).toBeVisible();
    await expect(page.getByText("TENANT_ADMIN").first()).toBeVisible();
    await expect(page.getByText(new RegExp(`${TENANTS.northstar.name} ·`)).first()).toBeVisible();
    await capture(page, "05-admin-login.png");
    await capture(page, "03-organization-northstar.png");

    await logoutViaUi(page);
    await expect(page).toHaveURL(/\/login/);
  });

  test("employee signs in and sees a distinct identity and role", async ({ page }) => {
    await loginViaUi(page, TENANTS.northstar.employee);
    await expect(page.getByText("Test User 1-001").first()).toBeVisible();
    await expect(page.getByText("EMPLOYEE").first()).toBeVisible();
    await capture(page, "06-employee-login.png");
  });

  test("suspended account is denied", async ({ page }) => {
    await page.goto("/login");
    await page.getByLabel(/work email/i).fill(SUSPENDED_USER);
    await page.getByRole("button", { name: /continue/i }).click();
    await expect(page.getByText(/suspended or disabled/i)).toBeVisible({ timeout: 20_000 });
    await expect(page).toHaveURL(/\/login/);
    await capture(page, "24-suspended-user-denial.png");
  });

  test("tenant inventory shows all eight organizations", async ({ page }) => {
    await loginViaUi(page, TENANTS.northstar.admin);
    await page.goto("/developer");
    await expect(page.getByText("Developer Testing Lab")).toBeVisible();
    await expect(page.getByText("8 organizations")).toBeVisible();
    for (const name of [
      "Northstar Financial Group",
      "Cedarline Health Network",
      "AtlasWorks Software",
      "HarborPoint Logistics",
      "Meadowbrook Learning",
      "Orbit Retail Holdings",
      "Redwood & Finch Legal",
      "SummitGrid Energy",
    ]) {
      await expect(page.locator("tbody").getByText(name, { exact: true }).first()).toBeVisible();
    }
    await capture(page, "02-tenant-inventory.png", { fullPage: true });
  });

  test("second tenant establishes its own organization context", async ({ browser }) => {
    const context = await browser.newContext();
    const page = await context.newPage();
    await loginViaUi(page, TENANTS.cedar.admin);
    await expect(page.getByText(new RegExp(`${TENANTS.cedar.name} ·`)).first()).toBeVisible();
    await capture(page, "04-organization-second-tenant.png");
    await context.close();
  });
});
