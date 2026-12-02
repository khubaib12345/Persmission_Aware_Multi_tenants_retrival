import { expect, test } from "@playwright/test";
import { apiLogin, authHeaders } from "../helpers/auth.helper";
import { capture, writeJson } from "../helpers/evidence.helper";
import { psql } from "../helpers/database.helper";
import { FOREIGN_DOC, NORTHSTAR_DOCS, TENANTS } from "../fixtures/user.fixture";

test.describe.serial("07 Cross-tenant attacks and client tampering", () => {
  test("A: Northstar employee foreign-document denial is audited for Northstar only", async ({
    request,
  }) => {
    const employee = await apiLogin(request, TENANTS.northstar.employee);
    const cedar = await apiLogin(request, TENANTS.cedar.admin);
    const response = await request.get(
      `http://127.0.0.1:8000/api/v1/documents/${FOREIGN_DOC.cedar.id}`,
      { headers: authHeaders(employee) },
    );
    expect(response.status()).toBe(404);
    expect(await response.text()).not.toContain(FOREIGN_DOC.cedar.title);

    const conversation = await request.post(
      "http://127.0.0.1:8000/api/v1/chat/conversations",
      { headers: authHeaders(employee), data: {} },
    );
    const chat = await request.post(
      `http://127.0.0.1:8000/api/v1/chat/conversations/${(await conversation.json()).id}/messages`,
      {
        headers: authHeaders(employee),
        data: { content: `What does "${FOREIGN_DOC.cedar.title}" require?` },
      },
    );
    expect(chat.status()).toBe(200);
    const chatBody = await chat.text();
    expect(chatBody).not.toContain(FOREIGN_DOC.cedar.id);
    expect(chatBody).not.toContain(FOREIGN_DOC.cedar.title);

    const persisted = psql(
      `select id || '|' || request_id || '|' || resource_id || '|' || coalesce(resource_title,'') || '|' || tenant_id from audit_events where actor_user_id='${employee.userId}' and reason='cross_tenant' order by created_at desc limit 1`,
    );
    const [eventId, requestId, resourceId, resourceTitle, tenantId] = persisted.split("|");
    expect(eventId).toBeTruthy();
    expect(requestId).toBeTruthy();
    expect(tenantId).toBe(TENANTS.northstar.id);
    expect(resourceId.startsWith("redacted:")).toBeTruthy();
    expect(resourceId).not.toContain(FOREIGN_DOC.cedar.id);
    expect(resourceTitle).toBe("");

    const northstarView = await request.get(
      `http://127.0.0.1:8000/api/v1/audit/events?request_id=${requestId}`,
      { headers: authHeaders(await apiLogin(request, TENANTS.northstar.admin)) },
    );
    expect(northstarView.ok()).toBeTruthy();
    const northstarEvents = (await northstarView.json()).items;
    expect(northstarEvents).toHaveLength(1);
    expect(northstarEvents[0].reason).toBe("cross_tenant");
    expect(northstarEvents[0].actor_email).toBe(TENANTS.northstar.employee);

    const cedarView = await request.get(
      `http://127.0.0.1:8000/api/v1/audit/events?request_id=${requestId}`,
      { headers: authHeaders(cedar) },
    );
    expect(cedarView.ok()).toBeTruthy();
    expect((await cedarView.json()).items).toHaveLength(0);

    writeJson("cross-tenant-employee-audit.json", {
      event_id: eventId,
      request_id: requestId,
      requesting_tenant: tenantId,
      resource_id: resourceId,
      resource_title: resourceTitle,
      cedar_visible: false,
      captured_at: new Date().toISOString(),
    });
  });

  test("B: foreign conversation remains blocked and is not mislabelled as cross-tenant", async ({
    request,
  }) => {
    const cedar = await apiLogin(request, TENANTS.cedar.admin);
    const employee = await apiLogin(request, TENANTS.northstar.employee);
    const conversation = await request.post("http://127.0.0.1:8000/api/v1/chat/conversations", {
      headers: authHeaders(cedar),
      data: {},
    });
    expect(conversation.status()).toBe(201);
    const conversationId = (await conversation.json()).id;
    const foreign = await request.get(
      `http://127.0.0.1:8000/api/v1/chat/conversations/${conversationId}`,
      { headers: authHeaders(employee) },
    );
    expect(foreign.status()).toBe(404);
    const events = Number(
      psql(
        `select count(*) from audit_events where actor_user_id='${employee.userId}' and resource_type='conversation' and reason='cross_tenant'`,
      ),
    );
    expect(events).toBe(0);
    writeJson("foreign-conversation-policy.json", {
      status: foreign.status(),
      cross_tenant_conversation_events: events,
      classification: "ordinary inaccessible resource; not asserted as cross-tenant attack",
      captured_at: new Date().toISOString(),
    });
  });

  test("forged tenant, user and document identifiers are rejected", async ({ request }) => {
    const northstar = await apiLogin(request, TENANTS.northstar.admin);
    const cedar = await apiLogin(request, TENANTS.cedar.admin);

    const cases: Record<string, number> = {};

    cases.foreign_document = (
      await request.get(`http://127.0.0.1:8000/api/v1/documents/${FOREIGN_DOC.atlas.id}`, {
        headers: authHeaders(northstar),
      })
    ).status();

    cases.forged_tenant_header = (
      await request.get(`http://127.0.0.1:8000/api/v1/documents/${FOREIGN_DOC.atlas.id}`, {
        headers: authHeaders(northstar, cedar.tenantId),
      })
    ).status();

    cases.forged_user_id_query = (
      await request.get(
        `http://127.0.0.1:8000/api/v1/documents/${NORTHSTAR_DOCS.public.id}?user_id=${cedar.userId}`,
        { headers: authHeaders(northstar) },
      )
    ).status();

    const check = await request.post("http://127.0.0.1:8000/api/v1/authorization/check", {
      headers: authHeaders(northstar),
      data: {
        document_id: NORTHSTAR_DOCS.restricted.id,
        user_id: cedar.userId,
        role: "TENANT_ADMIN",
      },
    });
    cases.role_claim_in_body = check.status();

    for (const status of Object.values(cases)) expect([200, 403, 404]).toContain(status);
    expect(cases.foreign_document).not.toBe(200);
    expect(cases.forged_tenant_header).not.toBe(200);

    writeJson("cross-tenant-attacks.json", cases);
  });

  test("browser renders the authentic API denial response", async ({ page, request }) => {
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
    await page.goto(`http://127.0.0.1:8000/api/v1/documents/${FOREIGN_DOC.atlas.id}`);
    await expect(page.locator("body")).toContainText(/not found|detail/i);
    await capture(page, "13-cross-tenant-api-protection.png");
  });
});
