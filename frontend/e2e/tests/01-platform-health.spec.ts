import { expect, test } from "@playwright/test";
import { loginViaUi } from "../helpers/auth.helper";
import { capture, writeJson } from "../helpers/evidence.helper";
import { API, TENANTS } from "../fixtures/user.fixture";

test.describe.serial("01 Platform health", () => {
  test("services report live health and integrations", async ({ page, request }) => {
    const health = await request.get(`${API}/api/v1/health`);
    const ready = await request.get(`${API}/api/v1/health/ready`);
    const ollama = await request.get("http://127.0.0.1:11434/api/tags");
    expect(health.ok()).toBeTruthy();
    expect(ready.ok()).toBeTruthy();
    expect(ollama.ok()).toBeTruthy();

    const healthBody = await health.json();
    const readyBody = await ready.json();
    const models = (await ollama.json()) as { models: { name: string }[] };
    expect(models.models.some((m) => m.name.startsWith("qwen2.5:3b"))).toBeTruthy();

    await loginViaUi(page, TENANTS.northstar.admin);
    await page.goto("/system");
    await expect(page.getByText("System health & settings")).toBeVisible();
    await expect(page.getByText("PostgreSQL + pgvector")).toBeVisible();
    await expect(page.getByText("LLM provider")).toBeVisible();
    await expect(page.getByText("qwen2.5:3b").first()).toBeVisible();

    await capture(page, "01-platform-health.png");
    await capture(page, "31-system-health-integrations.png", { fullPage: true });

    writeJson("service-health.json", {
      backend: healthBody,
      readiness: readyBody,
      ollama_models: models.models.map((m) => m.name),
      checked_at: new Date().toISOString(),
    });
  });
});
