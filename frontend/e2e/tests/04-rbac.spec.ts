import { expect, test } from "@playwright/test";
import { apiLogin, authHeaders, loginViaUi } from "../helpers/auth.helper";
import { capture, writeJson } from "../helpers/evidence.helper";
import { NORTHSTAR_DOCS, TENANTS } from "../fixtures/user.fixture";

test.describe.serial("04 RBAC and department policy", () => {
  test("employee and admin receive different effective permissions", async ({ request }) => {
    const employee = await apiLogin(request, TENANTS.northstar.employee);
    const admin = await apiLogin(request, TENANTS.northstar.admin);

    expect(admin.permissions).toContain("audit.read");
    expect(admin.permissions).toContain("documents.read.restricted");
    expect(employee.permissions).toContain("documents.read");
    expect(employee.permissions).not.toContain("audit.read");
    expect(employee.permissions).not.toContain("documents.read.restricted");

    const employeeRestricted = await request.get(
      `http://127.0.0.1:8000/api/v1/documents/${NORTHSTAR_DOCS.restricted.id}/content`,
      { headers: authHeaders(employee) },
    );
    expect([403, 404]).toContain(employeeRestricted.status());

    const adminRestricted = await request.get(
      `http://127.0.0.1:8000/api/v1/documents/${NORTHSTAR_DOCS.restricted.id}/content`,
      { headers: authHeaders(admin) },
    );
    expect(adminRestricted.ok()).toBeTruthy();

    const employeeList = await request.get("http://127.0.0.1:8000/api/v1/documents?limit=100", {
      headers: authHeaders(employee),
    });
    const adminList = await request.get("http://127.0.0.1:8000/api/v1/documents?limit=100", {
      headers: authHeaders(admin),
    });
    const employeeTotal = ((await employeeList.json()) as any).total as number;
    const adminTotal = ((await adminList.json()) as any).total as number;
    expect(employeeTotal).toBeLessThan(adminTotal);

    writeJson("rbac-matrix.json", {
      employee: {
        email: employee.email,
        roles: employee.roles,
        permissions: employee.permissions,
        visible_documents: employeeTotal,
        restricted_content_status: employeeRestricted.status(),
      },
      admin: {
        email: admin.email,
        roles: admin.roles,
        permissions: admin.permissions,
        visible_documents: adminTotal,
        restricted_content_status: adminRestricted.status(),
      },
    });
  });

  test("employee UI hides administrative navigation", async ({ page }) => {
    await loginViaUi(page, TENANTS.northstar.employee);
    await expect(page.getByRole("link", { name: "AI Workspace" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Audit & Security" })).toHaveCount(0);
    await expect(page.getByRole("link", { name: "People & Roles" })).toHaveCount(0);
    await page.goto("/audit");
    await expect(page.getByText("Audit access required")).toBeVisible();
    await capture(page, "14-rbac-permission-matrix.png");
  });

  test("admin can see roles, groups and the document classification mix", async ({ page }) => {
    await loginViaUi(page, TENANTS.northstar.admin);
    await page.goto("/people");
    await expect(page.getByText("People & roles")).toBeVisible();
    await page.getByRole("button", { name: /^roles$/i }).click();
    await expect(page.getByText("TENANT_ADMIN").first()).toBeVisible();
    await capture(page, "15-department-access-control.png", { fullPage: true });
  });
});
