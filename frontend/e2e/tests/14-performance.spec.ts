import { expect, test } from "@playwright/test";
import { apiLogin, authHeaders } from "../helpers/auth.helper";
import { writeJson } from "../helpers/evidence.helper";
import { TENANTS } from "../fixtures/user.fixture";

const API = "http://127.0.0.1:8000";

test.describe.serial("14 Performance and stability", () => {
  test("measure real health, retrieval and generation latency", async ({ request }) => {
    const samples: Record<string, number> = {};
    for (let i = 0; i < 3; i += 1) {
      const started = Date.now();
      const response = await request.get(`${API}/api/v1/health`);
      expect(response.ok()).toBeTruthy();
      samples[`health_${i + 1}_ms`] = Date.now() - started;
    }

    const admin = await apiLogin(request, TENANTS.northstar.admin);
    const conversation = await request.post(`${API}/api/v1/chat/conversations`, {
      headers: authHeaders(admin),
      data: {},
    });
    expect(conversation.ok(), await conversation.text()).toBeTruthy();
    const { id } = (await conversation.json()) as { id: string };
    expect(id).toBeTruthy();

    const started = Date.now();
    const stream = await request.post(`${API}/api/v1/chat/conversations/${id}/messages`, {
      headers: { ...authHeaders(admin), Accept: "text/event-stream" },
      data: {
        content:
          "According to the Retail Banking Policy, summarize the main responsibilities in two sentences.",
      },
      timeout: 180_000,
    });
    const elapsed = Date.now() - started;
    expect(stream.ok()).toBeTruthy();
    const body = await stream.text();
    expect(body).toContain("event: done");

    const metaMatch = body.match(/event: meta\s+data: (\{.*?\})\s+\n/s);
    const meta = metaMatch ? JSON.parse(metaMatch[1]) : null;

    writeJson("performance.json", {
      environment: "local development, CPU-only Ollama",
      measured_at: new Date().toISOString(),
      health_latency_ms: samples,
      chat_total_latency_ms: elapsed,
      retrieval_latency_ms: meta?.retrieval?.duration_ms ?? null,
      time_to_first_token_ms: null,
      provider: meta?.provider ?? null,
      model: meta?.model ?? null,
      is_llm: meta?.is_llm ?? null,
      retrieval: meta?.retrieval ?? null,
      note: "Single controlled sample. P50/P95/P99 require a larger sample and are not claimed.",
    });
  });
});
