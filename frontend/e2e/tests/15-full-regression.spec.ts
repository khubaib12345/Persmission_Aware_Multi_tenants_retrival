import { expect, test } from "@playwright/test";
import { apiLogin, authHeaders } from "../helpers/auth.helper";
import { writeJson } from "../helpers/evidence.helper";
import { psql } from "../helpers/database.helper";
import { FOREIGN_DOC, NORTHSTAR_DOCS, TENANTS } from "../fixtures/user.fixture";

const API = "http://127.0.0.1:8000";

test.describe.serial("15 Full regression invariants", () => {
  test("live dataset, RLS and security decisions remain intact", async ({ request }) => {
    const counts = {
      tenants: Number(psql("select count(*) from tenants")),
      users: Number(psql("select count(*) from users")),
      documents: Number(psql("select count(*) from documents")),
      chunks: Number(psql("select count(*) from document_chunks")),
      groups: Number(psql("select count(*) from groups")),
      role_permissions: Number(psql("select count(*) from role_permissions")),
      document_acls: Number(psql("select count(*) from document_access_policies")),
    };
    expect(counts.tenants).toBe(8);
    expect(counts.users).toBe(160);
    expect(counts.documents).toBe(200);
    expect(counts.chunks).toBe(600);

    const admin = await apiLogin(request, TENANTS.northstar.admin);
    const employee = await apiLogin(request, TENANTS.northstar.employee);
    const allowed = await request.get(
      `${API}/api/v1/documents/${NORTHSTAR_DOCS.public.id}/content`,
      { headers: authHeaders(employee) },
    );
    const denied = await request.get(
      `${API}/api/v1/documents/${NORTHSTAR_DOCS.confidential.id}/content`,
      { headers: authHeaders(employee) },
    );
    const foreign = await request.get(
      `${API}/api/v1/documents/${FOREIGN_DOC.atlas.id}`,
      { headers: authHeaders(admin) },
    );

    expect(allowed.ok()).toBeTruthy();
    expect([403, 404]).toContain(denied.status());
    expect([403, 404]).toContain(foreign.status());

    writeJson("regression-invariants.json", {
      counts,
      public_document_status: allowed.status(),
      confidential_document_status: denied.status(),
      foreign_document_status: foreign.status(),
    });
  });
});
