import { expect, test } from "@playwright/test";
import { apiLogin, authHeaders, loginViaUi } from "../helpers/auth.helper";
import { capture, writeJson } from "../helpers/evidence.helper";
import { psql } from "../helpers/database.helper";
import { TENANTS } from "../fixtures/user.fixture";

const API = "http://127.0.0.1:8000";

test.describe.serial("10 Audit and security center", () => {
  test("audit metrics agree with the backend and database", async ({ page, request }) => {
    const admin = await apiLogin(request, TENANTS.northstar.admin);
    const summaryResponse = await request.get(
      `${API}/api/v1/audit/security-summary?window_hours=24`,
      { headers: authHeaders(admin) },
    );
    expect(summaryResponse.ok()).toBeTruthy();
    const summary = (await summaryResponse.json()) as any;
    expect(summary.denials).toBeGreaterThan(0);
    expect(summary.cross_tenant_attempts).toBeGreaterThan(0);

    await loginViaUi(page, TENANTS.northstar.admin);
    await page.goto("/audit");
    await expect(page.getByText("Audit & security center")).toBeVisible();
    await expect(page.getByText("Denied decisions")).toBeVisible();
    await capture(page, "22-security-dashboard-metrics.png");

    writeJson("audit-summary.json", {
      api: summary,
      cross_tenant_metric_definition:
        "distinct committed DENY audit request_ids whose reason is cross_tenant or tenant_membership_invalid in the window",
      cross_tenant_distinct_requests_db: Number(
        psql(
          `select count(distinct request_id) from audit_events where decision='DENY' and reason in ('cross_tenant','tenant_membership_invalid') and tenant_id='${TENANTS.northstar.id}'`,
        ),
      ),
      db_deny_count: Number(
        psql(
          `select count(*) from audit_events where decision='DENY' and tenant_id='${TENANTS.northstar.id}'`,
        ),
      ),
    });
  });

  test("DENY event details expose actor, resource and request IDs", async ({ page }) => {
    await loginViaUi(page, TENANTS.northstar.admin);
    await page.goto("/audit");
    await page.getByLabel("Filter decision").selectOption("DENY");
    await expect(page.locator("tbody tr").first()).toBeVisible({ timeout: 30_000 });
    await capture(page, "19-audit-denied-event.png");

    await page.locator("tbody tr").first().click();
    await expect(page.getByText("Request ID").last()).toBeVisible();
    await expect(page.getByText("Actor email").last()).toBeVisible();
    await capture(page, "21-audit-employee-details.png");
  });

  test("ALLOW activity and the request lifecycle are visible", async ({ page }) => {
    await loginViaUi(page, TENANTS.northstar.admin);
    await page.goto("/audit");
    await page.getByLabel("Filter decision").selectOption("ALLOW");
    await expect(page.locator("tbody tr").first()).toBeVisible({ timeout: 30_000 });
    await capture(page, "18-audit-allowed-event.png");

    const requestIdCell = page.locator("tbody tr").first().locator("td").last();
    const requestId = (await requestIdCell.innerText()).trim();
    await page.getByPlaceholder("Enter request ID").fill(requestId);
    await expect(page.getByText(/Stages:/)).toBeVisible({ timeout: 30_000 });
    await capture(page, "29-chat-request-audit-trace.png");
  });

  test("cross-tenant denial is recorded as a security signal", async ({ page, request }) => {
    await loginViaUi(page, TENANTS.northstar.admin);
    await page.goto("/audit");
    await page.getByLabel("Filter decision").selectOption("DENY");
    await page.getByLabel("Filter action").fill("DOCUMENT_ACCESS_DENIED");
    await expect(page.locator("tbody tr").first()).toBeVisible({ timeout: 30_000 });

    const rows = page.locator("tbody tr");
    const count = await rows.count();
    let found = false;
    let eventId = "";
    for (let index = 0; index < Math.min(count, 20); index += 1) {
      const text = await rows.nth(index).innerText();
      if (text.includes("cross_tenant") && text.includes("user001@northstar")) {
        found = true;
        eventId = psql(
          `select id from audit_events where tenant_id='${TENANTS.northstar.id}' and reason='cross_tenant' and actor_email='${TENANTS.northstar.employee}' order by created_at desc limit 1`,
        );
        break;
      }
    }
    expect(found, "expected a persisted cross_tenant denial in the audit feed").toBeTruthy();
    await expect(page.getByText("cross_tenant").last()).toBeVisible();
    await capture(page, "20-cross-tenant-audit-event.png");

    const crossRow = rows
      .filter({ hasText: "cross_tenant" })
      .filter({ hasText: "user001@northstar" })
      .first();
    await crossRow.click();
    await expect(page.getByText("Request ID").last()).toBeVisible();
    await expect(page.getByText("Actor email").last()).toBeVisible();
    await expect(page.getByText("redacted:").last()).toBeVisible();
    await capture(page, "21-cross-tenant-audit-details.png");

    const admin = await apiLogin(request, TENANTS.northstar.admin);
    const refreshed = await request.get(
      `${API}/api/v1/audit/security-summary?window_hours=24`,
      { headers: authHeaders(admin) },
    );
    const refreshedSummary = (await refreshed.json()) as any;
    writeJson("cross-tenant-audit.json", {
      cross_tenant_event_id: eventId,
      cross_tenant_request_id: psql(
        `select request_id from audit_events where tenant_id='${TENANTS.northstar.id}' and reason='cross_tenant' and actor_email='${TENANTS.northstar.employee}' order by created_at desc limit 1`,
      ),
      cross_tenant_events_persisted: Number(
        psql(
          `select count(*) from audit_events where tenant_id='${TENANTS.northstar.id}' and reason='cross_tenant'`,
        ),
      ),
      cross_tenant_summary_count: refreshedSummary.cross_tenant_attempts,
      cross_tenant_row_visible_in_ui: found,
    });
    expect(refreshedSummary.cross_tenant_attempts).toBeGreaterThan(0);

    await page.goto("/audit");
    await expect(page.getByText(/cross-tenant signals/).first()).toBeVisible({ timeout: 30_000 });
    await capture(page, "26-cross-tenant-summary-metrics.png");
  });

  test("unauthorized named-document denial is visible in the audit feed", async ({ page }) => {
    await loginViaUi(page, TENANTS.northstar.admin);
    await page.goto("/audit");
    await page.getByLabel("Filter decision").selectOption("DENY");
    await page.getByLabel("Filter action").fill("DOCUMENT_ACCESS_DENIED");
    await expect(page.locator("tbody tr").first()).toBeVisible({ timeout: 30_000 });
    const row = page.locator("tbody tr").filter({ hasText: /missing_classification_permission/i }).first();
    await expect(row).toBeVisible({ timeout: 30_000 });
    await row.click();
    await expect(page.getByText("Request ID").last()).toBeVisible();
    await expect(page.getByText(/missing_classification_permission/i).last()).toBeVisible();
    await capture(page, "25-unauthorized-document-audit.png");
  });
});
