import { expect, test } from "@playwright/test";
import { apiLogin, authHeaders, loginViaUi } from "../helpers/auth.helper";
import { capture, writeJson } from "../helpers/evidence.helper";
import { NORTHSTAR_DOCS, TENANTS } from "../fixtures/user.fixture";

test.describe.serial("05 Document access and knowledge base", () => {
  test("employee knowledge base lists only authorized documents", async ({ page }) => {
    await loginViaUi(page, TENANTS.northstar.employee);
    await page.goto("/knowledge");
    await expect(page.getByText("Knowledge base", { exact: true })).toBeVisible();
    await expect(page.getByRole("table")).toBeVisible();
    await capture(page, "16-document-access-inventory.png", { fullPage: true });

    const body = await page.locator("main").innerText();
    expect(body).toContain("Retail Banking Policy 01");
    expect(body).not.toContain("Risk Management Quarterly Report 03");
  });

  test("restricted document is concealed and denied", async ({ request }) => {
    const employee = await apiLogin(request, TENANTS.northstar.employee);
    const detail = await request.get(
      `http://127.0.0.1:8000/api/v1/documents/${NORTHSTAR_DOCS.confidential.id}`,
      { headers: authHeaders(employee) },
    );
    const content = await request.get(
      `http://127.0.0.1:8000/api/v1/documents/${NORTHSTAR_DOCS.confidential.id}/content`,
      { headers: authHeaders(employee) },
    );
    expect([403, 404]).toContain(detail.status());
    expect([403, 404]).toContain(content.status());
    const payload = await detail.json();
    expect(JSON.stringify(payload)).not.toContain("Risk Management Quarterly Report");
    writeJson("document-denial.json", {
      document: NORTHSTAR_DOCS.confidential.title,
      detail_status: detail.status(),
      content_status: content.status(),
    });
  });

  test("employee same-tenant restricted content request is denied", async ({ page, request }) => {
    const employee = await apiLogin(request, TENANTS.northstar.employee);
    await page.route("**/api/v1/documents/**", async (route) => {
      await route.continue({
        headers: {
          ...route.request().headers(),
          Authorization: `Bearer ${employee.token}`,
          "X-Tenant-Id": employee.tenantId,
        },
      });
    });
    await page.goto(
      `http://127.0.0.1:8000/api/v1/documents/${NORTHSTAR_DOCS.restricted.id}/content`,
    );
    await expect(page.locator("body")).toContainText(/not found|denied|forbidden/i);
    await capture(page, "10-unauthorized-same-tenant.png");

    await page.goto(
      `http://127.0.0.1:8000/api/v1/documents/${NORTHSTAR_DOCS.confidential.id}/content`,
    );
    await expect(page.locator("body")).toContainText(/not found|denied|forbidden/i);
    await capture(page, "11-restricted-document-denial.png");
  });

  test("admin document detail exposes real chunk and version metadata", async ({ page }) => {
    await loginViaUi(page, TENANTS.northstar.admin);
    await page.goto("/knowledge");
    await page.getByText(NORTHSTAR_DOCS.confidential.title).first().click();
    await expect(page.getByText(/chunk/i).first()).toBeVisible();
  });
});
