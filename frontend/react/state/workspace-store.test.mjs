import assert from "node:assert/strict";
import { test } from "node:test";

const { createEmptyWorkspaceSnapshot, createWorkspaceStore } = await import("./workspace-store.ts");

test("workspace store rejects a late response from the previous project", () => {
  const store = createWorkspaceStore(createEmptyWorkspaceSnapshot());
  const alpha = store.beginProjectSwitch("alpha");
  const beta = store.beginProjectSwitch("beta");

  assert.equal(store.applyProjectSnapshot(alpha, { ...createEmptyWorkspaceSnapshot(), projectId: "alpha" }), false);
  assert.equal(store.getSnapshot().projectId, "beta");
  assert.equal(store.getSnapshot().generation, beta.generation);

  assert.equal(store.applyProjectSnapshot(beta, { ...createEmptyWorkspaceSnapshot(), projectId: "beta" }), true);
  assert.equal(store.getSnapshot().status, "ready");
  assert.equal(store.getSnapshot().snapshot.projectId, "beta");
});

test("workspace store exposes a subscribe/getSnapshot contract for React", () => {
  const store = createWorkspaceStore(createEmptyWorkspaceSnapshot());
  let calls = 0;
  const unsubscribe = store.subscribe(() => { calls += 1; });
  const token = store.beginProjectSwitch("default");
  store.failProjectSwitch(token, new Error("offline"));
  unsubscribe();
  store.beginProjectSwitch("another");

  assert.equal(calls, 2);
  assert.equal(store.getSnapshot().status, "loading");
});
