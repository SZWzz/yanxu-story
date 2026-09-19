import assert from "node:assert/strict";
import { test } from "node:test";

const { createApiClient } = await import("./api-client.ts");
const { createDocumentService } = await import("./document-service.ts");
const { createProjectService } = await import("./project-service.ts");
const { createStoryService } = await import("./story-service.ts");
const { createSettingsService } = await import("./settings-service.ts");
const { createAgentTransport } = await import("./agent-transport.ts");

test("domain services share the scoped API boundary instead of rebuilding project query strings", async () => {
  const calls = [];
  const api = createApiClient({
    fetchImpl: async (input, init) => {
      calls.push({ url: new URL(String(input)), init });
      return new Response(JSON.stringify({ ok: true, sessions: [], notes: [], chapters: [], entities: [], relationships: [] }), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    },
  });

  await createProjectService(api).listNotes("alpha", { limit: 5 });
  await createDocumentService(api).save("alpha", "chapters/opening.md", { content: "draft", syncStoryRules: false });
  await createStoryService(api).listEntities("alpha");
  await createSettingsService(api).config();
  await createAgentTransport(api).getSession("alpha", "session-1");

  assert.equal(calls.length, 5);
  assert.equal(calls[0].url.searchParams.get("project_id"), "alpha");
  assert.equal(calls[0].url.searchParams.get("limit"), "5");
  assert.equal(calls[1].url.pathname, "/api/notes/chapters/opening.md");
  assert.equal(calls[1].init.method, "POST");
  assert.deepEqual(JSON.parse(calls[1].init.body), { content: "draft", sync_story_rules: false });
  assert.equal(calls[1].url.searchParams.get("project_id"), "alpha");
  assert.equal(calls[2].url.searchParams.get("project_id"), "alpha");
  assert.equal(calls[3].url.searchParams.has("project_id"), false, "global settings stay unscoped");
  assert.equal(calls[4].url.pathname, "/api/agent/sessions/session-1");
  assert.equal(calls[4].url.searchParams.get("project_id"), "alpha");
});

test("agent stream URL carries the durable sequence cursor and project boundary", async () => {
  globalThis.window = { location: { origin: "https://storyide.test" } };
  const api = createApiClient({ fetchImpl: async () => new Response("{}") });
  const url = new URL(createAgentTransport(api).streamUrl("alpha", "session 1", 17));
  assert.equal(url.pathname, "/api/agent/sessions/session%201/events/stream");
  assert.equal(url.searchParams.get("project_id"), "alpha");
  assert.equal(url.searchParams.get("after"), "17");
});
