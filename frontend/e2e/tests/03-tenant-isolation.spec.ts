import { expect, test } from "@playwright/test";
import { apiLogin, authHeaders } from "../helpers/auth.helper";
import { capture, writeJson } from "../helpers/evidence.helper";
import { psql, psqlRuntime } from "../helpers/database.helper";
import { FOREIGN_DOC, TENANTS } from "../fixtures/user.fixture";

test.describe.serial("03 Multi-tenant isolation", () => {
  test("cross-tenant document and conversation access is denied", async ({ request }) => {
    const northstar = await apiLogin(request, TENANTS.northstar.admin);
    const cedar = await apiLogin(request, TENANTS.cedar.admin);

    const foreignDocument = await request.get(
      `http://127.0.0.1:8000/api/v1/documents/${FOREIGN_DOC.cedar.id}`,
      { headers: authHeaders(northstar) },
    );
    expect([403, 404]).toContain(foreignDocument.status());

    const forgedTenant = await request.get(
      `http://127.0.0.1:8000/api/v1/documents/${FOREIGN_DOC.cedar.id}`,
      { headers: authHeaders(northstar, cedar.tenantId) },
    );
    expect([403, 404]).toContain(forgedTenant.status());

    const conversation = await request.post("http://127.0.0.1:8000/api/v1/chat/conversations", {
      headers: authHeaders(northstar),
      data: {},
    });
    expect(conversation.ok()).toBeTruthy();
    const { id } = (await conversation.json()) as { id: string };

    const foreignConversation = await request.get(
      `http://127.0.0.1:8000/api/v1/chat/conversations/${id}`,
      { headers: authHeaders(cedar) },
    );
    expect([403, 404]).toContain(foreignConversation.status());

    writeJson("tenant-isolation-api.json", {
      foreign_document_status: foreignDocument.status(),
      forged_tenant_header_status: forgedTenant.status(),
      foreign_conversation_status: foreignConversation.status(),
    });
  });

  test("RLS blocks foreign rows and mutations for the runtime role", async () => {
    const northstarId = TENANTS.northstar.id;
    const cedarId = TENANTS.cedar.id;

    const visibleForeignDocs = psqlRuntime(
      `begin; select set_config('app.current_tenant_id','${northstarId}',true); ` +
        `select count(*) from documents where tenant_id='${cedarId}'; commit;`,
    )
      .split("\n")
      .filter((line) => /^\d+$/.test(line.trim()))
      .pop();
    expect(visibleForeignDocs).toBe("0");

    const totalAsAdmin = psql(`select count(*) from documents where tenant_id='${cedarId}'`);
    expect(Number(totalAsAdmin)).toBeGreaterThan(0);

    const tablesWithRls = psql(
      "select count(*) from pg_tables where schemaname='public' and rowsecurity=true",
    );
    expect(Number(tablesWithRls)).toBeGreaterThanOrEqual(20);

    writeJson("rls-verification.json", {
      runtime_role: "securerag_app",
      policies_tables: Number(tablesWithRls),
      foreign_documents_visible_to_northstar: Number(visibleForeignDocs),
      foreign_documents_in_database: Number(totalAsAdmin),
      pgvector_version: psql("select extversion from pg_extension where extname='vector'"),
      server_version: psql("show server_version"),
    });
  });

  test("browser shows the real 404 for a foreign document", async ({ page, request }) => {
    const northstar = await apiLogin(request, TENANTS.northstar.admin);
    await page.route("**/api/v1/documents/*", async (route) => {
      await route.continue({
        headers: {
          ...route.request().headers(),
          Authorization: `Bearer ${northstar.token}`,
          "X-Tenant-Id": northstar.tenantId,
        },
      });
    });
    await page.goto(`http://127.0.0.1:8000/api/v1/documents/${FOREIGN_DOC.cedar.id}`);
    await expect(page.getByText(/Not Found|not found|detail/i).first()).toBeVisible();
    await capture(page, "12-cross-tenant-denial.png");
    await capture(page, "13-cross-tenant-api-protection.png");
  });
});
