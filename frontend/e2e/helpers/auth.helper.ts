import { expect, type APIRequestContext, type Page } from "@playwright/test";
import { API } from "../fixtures/user.fixture";

export type ApiSession = {
  email: string;
  token: string;
  tenantId: string;
  userId: string;
  displayName: string;
  roles: string[];
  permissions: string[];
};

/** Operate the real sign-in screen (development identity flow). */
export async function loginViaUi(page: Page, email: string) {
  await page.goto("/login");
  await page.getByLabel(/work email/i).fill(email);
  await page.getByRole("button", { name: /continue/i }).click();
  await expect(page).toHaveURL(/\/$/, { timeout: 30_000 });
  await expect(page.getByText("Active organization")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByLabel("Switch organization")).toBeVisible();
}

export async function logoutViaUi(page: Page) {
  await page.getByLabel("Sign out").click();
  await expect(page).toHaveURL(/\/login/, { timeout: 20_000 });
}

/** Obtain a real backend-issued token and tenant-scoped identity (not a forged JWT). */
export async function apiLogin(
  request: APIRequestContext,
  email: string,
): Promise<ApiSession> {
  const login = await request.post(`${API}/api/v1/auth/dev-login`, { data: { email } });
  expect(login.ok(), `dev-login failed for ${email}`).toBeTruthy();
  const { access_token: token } = (await login.json()) as { access_token: string };

  const unscoped = await request.get(`${API}/api/v1/auth/me`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  expect(unscoped.ok()).toBeTruthy();
  const withoutTenant = (await unscoped.json()) as any;
  expect(withoutTenant.memberships.length).toBeGreaterThan(0);
  const tenantId = withoutTenant.memberships[0].id as string;

  const meResponse = await request.get(`${API}/api/v1/auth/me`, {
    headers: { Authorization: `Bearer ${token}`, "X-Tenant-Id": tenantId },
  });
  expect(meResponse.ok()).toBeTruthy();
  const me = (await meResponse.json()) as any;
  return {
    email,
    token,
    tenantId,
    userId: me.user.id,
    displayName: me.user.display_name,
    roles: me.current_tenant?.roles ?? [],
    permissions: me.permissions ?? [],
  };
}

export function authHeaders(session: ApiSession, tenantId = session.tenantId) {
  return { Authorization: `Bearer ${session.token}`, "X-Tenant-Id": tenantId };
}

/** Switch the active organization through the real selector. */
export async function switchTenant(page: Page, tenantName: string) {
  await page.getByLabel("Switch organization").selectOption({ label: tenantName });
  await expect(page.getByLabel("Switch organization")).toHaveValue(/.+/);
  await expect(page.getByText(tenantName).first()).toBeVisible();
}
