import { expect, test } from "@playwright/test";
import { apiLogin, authHeaders, loginViaUi } from "../helpers/auth.helper";
import { capture, writeJson } from "../helpers/evidence.helper";
import { TENANTS } from "../fixtures/user.fixture";

const API = "http://127.0.0.1:8000";

test.describe.serial("13 Administrator governance", () => {
  test("admin interfaces expose live governance data", async ({ page }) => {
    await loginViaUi(page, TENANTS.northstar.admin);
    await page.goto("/people");
    await expect(page.getByText("People & roles")).toBeVisible();
    await capture(page, "14-rbac-permission-matrix.png", { fullPage: true });

    await page.goto("/permissions");
    await expect(page.getByText("Permission management")).toBeVisible();
    await expect(page.getByLabel("Document")).toBeVisible();

    await page.goto("/evaluation");
    await expect(page.getByText("Evaluation center")).toBeVisible();
    await capture(page, "30-evaluation-dashboard.png", { fullPage: true });
  });

  test("role revocation is recorded and reversible", async ({ page, request }) => {
    const admin = await apiLogin(request, TENANTS.northstar.admin);
    const users = await request.get(`${API}/api/v1/users?search=user011@northstar-finance`, {
      headers: authHeaders(admin),
    });
    expect(users.ok()).toBeTruthy();
    const payload = (await users.json()) as any;
    const user = payload.items[0];
    expect(user).toBeTruthy();
    const userId = user.id as string;

    const before = await request.get(`${API}/api/v1/users/${userId}/permissions`, {
      headers: authHeaders(admin),
    });
    const beforeBody = (await before.json()) as any;

    const revoke = await request.put(`${API}/api/v1/users/${userId}/roles`, {
      headers: authHeaders(admin),
      data: { role_names: [] },
    });
    expect(revoke.ok()).toBeTruthy();

    const revoked = await request.get(`${API}/api/v1/users/${userId}/permissions`, {
      headers: authHeaders(admin),
    });
    const revokedBody = (await revoked.json()) as any;
    expect((revokedBody.permissions ?? []).length).toBe(0);

    try {
      await loginViaUi(page, TENANTS.northstar.admin);
      await page.goto("/people");
      await page.getByLabel("Search users").fill("user011@northstar-finance");
      await page.getByText("Test User 1-011").first().click({ timeout: 30_000 });
      await expect(page.getByText("No roles assigned.")).toBeVisible({ timeout: 30_000 });
      await capture(page, "23-revoked-permission.png");

      // The audit trail must have captured the revocation.
      const events = await request.get(
        `${API}/api/v1/audit/events?limit=20&action=ROLES_CHANGED`,
        { headers: authHeaders(admin) },
      );
      const eventBody = (await events.json()) as any;
      expect((eventBody.items ?? []).length).toBeGreaterThan(0);
      writeJson("role-revocation.json", {
        user: user.email,
        before_permissions: beforeBody.permissions ?? [],
        after_permissions: revokedBody.permissions ?? [],
        audit_event_count: (eventBody.items ?? []).length,
        restored: false,
      });
    } finally {
      const restore = await request.put(`${API}/api/v1/users/${userId}/roles`, {
        headers: authHeaders(admin),
        data: { role_names: ["EMPLOYEE"] },
      });
      expect(restore.ok()).toBeTruthy();
      const restored = await request.get(`${API}/api/v1/users/${userId}/permissions`, {
        headers: authHeaders(admin),
      });
      const restoredBody = (await restored.json()) as any;
      expect((restoredBody.permissions ?? []).length).toBeGreaterThan(0);
    }
  });
});
