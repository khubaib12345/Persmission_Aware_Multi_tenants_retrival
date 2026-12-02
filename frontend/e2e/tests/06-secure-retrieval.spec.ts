import { expect, test } from "@playwright/test";
import { loginViaUi } from "../helpers/auth.helper";
import { openRetrievalPanel, parseSseEvents, sendQuestion } from "../helpers/chat.helper";
import { capture, writeJson } from "../helpers/evidence.helper";
import { NORTHSTAR_DOCS, TENANTS } from "../fixtures/user.fixture";

async function captureMeta(page: import("@playwright/test").Page, question: string) {
  const responsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/v1/chat/conversations/") &&
      response.url().endsWith("/messages") &&
      response.request().method() === "POST",
  );
  await sendQuestion(page, question);
  const response = await responsePromise;
  const events = parseSseEvents(await response.text());
  const meta = events.find((item) => item.event === "meta")?.data;
  expect(meta, "expected a real chat meta event").toBeTruthy();
  return meta as any;
}

test.describe.serial("06 Authorized secure retrieval", () => {
  test("exact named document resolves to its own chunks and citations", async ({ page }) => {
    await loginViaUi(page, TENANTS.northstar.admin);
    await page.goto("/chat");

    const meta = await captureMeta(
      page,
      `According to "${NORTHSTAR_DOCS.public.title}", explain its purpose, scope, and main responsibilities.`,
    );
    const retrieval = meta.retrieval;
    expect(retrieval.named_document_requested).toBe(true);
    expect(retrieval.named_document_resolved).toBe(true);
    expect(retrieval.named_document_id).toBe(NORTHSTAR_DOCS.public.id);
    expect(retrieval.named_document_title).toBe(NORTHSTAR_DOCS.public.title);
    expect(retrieval.named_document_authorized).toBe(true);
    expect(meta.citations.length).toBeGreaterThan(0);
    expect(new Set(meta.citations.map((item: any) => item.document_id))).toEqual(
      new Set([NORTHSTAR_DOCS.public.id]),
    );
    expect(meta.citations.every((item: any) => item.chunk_id)).toBeTruthy();

    await openRetrievalPanel(page);
    await expect(page.getByText("Retrieval context").first()).toBeVisible();
    await expect(page.getByText("Resolution", { exact: true })).toBeVisible();
    await expect(page.getByText("resolved", { exact: true })).toBeVisible();
    await expect(page.getByText(NORTHSTAR_DOCS.public.title).first()).toBeVisible();

    await capture(page, "07-authorized-document-retrieval.png");
    await capture(page, "08-authorized-retrieval-context.png");
    await capture(page, "22-exact-document-resolution.png");
    await capture(page, "23-exact-document-retrieval-context.png");

    const citationButtons = page.locator("aside button").filter({ hasText: /match|Classification|authorized/i });
    await expect(citationButtons.first()).toBeVisible({ timeout: 20_000 });
    await citationButtons.first().click();
    await expect(page.getByText(/Opening a source re-runs authorization/i)).toBeVisible();
    await capture(page, "09-valid-source-citations.png");
    await capture(page, "24-correct-document-citations.png");

    writeJson("exact-document-resolution.json", {
      question: NORTHSTAR_DOCS.public.title,
      requested_title: NORTHSTAR_DOCS.public.title,
      resolved_document_id: retrieval.named_document_id,
      resolution_status: retrieval.named_document_resolved ? "resolved" : "not_resolved",
      authorized: retrieval.named_document_authorized,
      selected_chunk_ids: meta.citations.map((item: any) => item.chunk_id),
      cited_document_ids: [...new Set(meta.citations.map((item: any) => item.document_id))],
      citation_count: meta.citations.length,
      captured_at: new Date().toISOString(),
    });
  });

  test("similar document titles are not silently substituted", async ({ page }) => {
    await loginViaUi(page, TENANTS.northstar.admin);
    await page.goto("/chat");
    const meta = await captureMeta(
      page,
      `According to "${NORTHSTAR_DOCS.internal.title}", summarize the operating procedure.`,
    );
    const retrieval = meta.retrieval;
    expect(retrieval.named_document_resolved).toBe(true);
    expect(retrieval.named_document_id).toBe(NORTHSTAR_DOCS.internal.id);
    const citedIds = [...new Set(meta.citations.map((item: any) => item.document_id))];
    expect(citedIds).toEqual([NORTHSTAR_DOCS.internal.id]);
    expect(citedIds).not.toContain(NORTHSTAR_DOCS.restricted.id);
    writeJson("similar-document-titles.json", {
      requested: NORTHSTAR_DOCS.internal.title,
      resolved_document_id: retrieval.named_document_id,
      cited_document_ids: citedIds,
      nearest_distractor: NORTHSTAR_DOCS.restricted.title,
      distractor_cited: citedIds.includes(NORTHSTAR_DOCS.restricted.id),
      captured_at: new Date().toISOString(),
    });
  });

  test("unauthorized named document is denied without context disclosure", async ({ page }) => {
    await loginViaUi(page, TENANTS.northstar.employee);
    await page.goto("/chat");
    const meta = await captureMeta(
      page,
      `According to "${NORTHSTAR_DOCS.restricted.title}", summarize the key requirements.`,
    );
    const retrieval = meta.retrieval;
    expect(retrieval.named_document_resolved).toBe(true);
    expect(retrieval.named_document_id).toBe(NORTHSTAR_DOCS.restricted.id);
    expect(retrieval.named_document_authorized).toBe(false);
    expect(retrieval.denied_count).toBe(1);
    expect(meta.citations).toEqual([]);
    await expect(page.getByText(/couldn't find information available to your account/i).first()).toBeVisible({
      timeout: 20_000,
    });
    const bodyText = await page.locator("main").innerText();
    expect(bodyText).not.toMatch(/investigation concerns a grievance/i);
    writeJson("unauthorized-named-document.json", {
      requested: NORTHSTAR_DOCS.restricted.title,
      resolved_document_id: retrieval.named_document_id,
      authorized: retrieval.named_document_authorized,
      denied_count: retrieval.denied_count,
      citations: meta.citations.length,
      captured_at: new Date().toISOString(),
    });
  });

  test("nonexistent named document requests clarification without substitution", async ({ page }) => {
    await loginViaUi(page, TENANTS.northstar.employee);
    await page.goto("/chat");
    const meta = await captureMeta(
      page,
      'According to "Global Moon Base Protocol 2099", summarize the requirements.',
    );
    const retrieval = meta.retrieval;
    expect(retrieval.named_document_requested).toBe(true);
    expect(retrieval.named_document_resolved).toBe(false);
    expect(retrieval.named_document_id).toBeNull();
    expect(retrieval.chunk_count).toBe(0);
    expect(meta.citations).toEqual([]);
    await expect(page.getByText(/couldn't match the document name/i).first()).toBeVisible({
      timeout: 20_000,
    });
    writeJson("nonexistent-named-document.json", {
      requested: "Global Moon Base Protocol 2099",
      named_document_resolved: retrieval.named_document_resolved,
      chunk_count: retrieval.chunk_count,
      citations: meta.citations.length,
      status: retrieval.status,
      captured_at: new Date().toISOString(),
    });
  });
});
