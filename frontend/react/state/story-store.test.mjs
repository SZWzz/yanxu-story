import test from "node:test";
import assert from "node:assert/strict";

const { createStoryStore } = await import("./story-store.ts");

test("story store rejects a late snapshot from a previous project", () => {
  const store = createStoryStore();
  const alpha = store.beginProjectSwitch("alpha");
  const beta = store.beginProjectSwitch("beta");
  assert.equal(store.applyProjectSnapshot(alpha, { projectId: "alpha", chapters: [{ id: "old" }] }), false);
  assert.equal(store.applyProjectSnapshot(beta, { projectId: "beta", chapters: [{ id: "new" }] }), true);
  assert.equal(store.getSnapshot().projectId, "beta");
  assert.deepEqual(store.getSnapshot().chapters, [{ id: "new" }]);
});

test("story store exposes explicit loading and error states", () => {
  const store = createStoryStore();
  const token = store.beginProjectSwitch("alpha");
  assert.equal(store.getSnapshot().status, "loading");
  assert.equal(store.failProjectSwitch(token, new Error("story unavailable")), true);
  assert.equal(store.getSnapshot().status, "error");
  assert.equal(store.getSnapshot().error, "story unavailable");
});
