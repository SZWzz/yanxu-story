import assert from "node:assert/strict";
import { test } from "node:test";

const { ApiError, RequestCanceledError, createApiClient } = await import("./api-client.ts");

test("project-scoped api client adds one context and keeps request options intact", async () => {
  const requests = [];
  const client = createApiClient({
    fetchImpl: async (input, init) => {
      requests.push({ input: String(input), init });
      return new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    },
  }).forProject("project-a");

  const payload = await client.json("/api/notes?limit=10", {
    method: "POST",
    body: JSON.stringify({ content: "draft" }),
    headers: { "content-type": "application/json" },
  });

  assert.deepEqual(payload, { ok: true });
  assert.equal(requests.length, 1);
  const url = new URL(requests[0].input);
  assert.equal(url.searchParams.get("project_id"), "project-a");
  assert.equal(url.searchParams.get("limit"), "10");
  assert.equal(requests[0].init.method, "POST");
  assert.equal(requests[0].init.credentials, "same-origin");
  assert.equal(requests[0].init.body, JSON.stringify({ content: "draft" }));
});

test("api client exposes bounded structured errors and preserves cancellation", async () => {
  const client = createApiClient({
    fetchImpl: async () => new Response(JSON.stringify({ code: "revision_conflict", message: "stale" }), {
      status: 409,
      headers: { "content-type": "application/json" },
    }),
  });

  await assert.rejects(
    client.json("/api/notes/chapter.md"),
    (error) => error instanceof ApiError
      && error.status === 409
      && error.code === "revision_conflict"
      && error.message === "stale",
  );

  const abortClient = createApiClient({
    fetchImpl: async () => {
      const error = new Error("aborted");
      error.name = "AbortError";
      throw error;
    },
  });
  await assert.rejects(abortClient.json("/api/slow"), (error) => error instanceof RequestCanceledError);
});
