import test from "node:test";
import assert from "node:assert/strict";

import { createEditorSession } from "./editor-session.js";

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

async function tick() {
  await new Promise((resolve) => setImmediate(resolve));
}

function harness() {
  const requests = [];
  const session = createEditorSession({
    persist: (snapshot) => {
      const pending = deferred();
      requests.push({ snapshot, pending });
      return pending.promise;
    },
  });
  session.replaceContext("chapter-a", { body: "" });
  return { requests, session };
}

test("a late save for A does not mark a newer edit B clean", async () => {
  const { requests, session } = harness();
  session.edit({ body: "A" });
  const saving = session.save();
  await tick();
  session.edit({ body: "B" });

  requests[0].pending.resolve();
  await tick();
  assert.equal(requests.length, 2);
  assert.equal(requests[1].snapshot.body, "B");
  assert.equal(session.getState().dirty, true);

  requests[1].pending.resolve();
  await saving;
  assert.equal(session.getState().dirty, false);
  assert.equal(session.getState().savedVersion, session.getState().editVersion);
});

test("a failed save keeps the session dirty and exposes the error", async () => {
  const { requests, session } = harness();
  session.edit({ body: "unsaved" });
  const saving = session.save();
  await tick();
  requests[0].pending.reject(new Error("disk unavailable"));

  await assert.rejects(saving, /disk unavailable/);
  assert.equal(session.getState().dirty, true);
  assert.equal(session.getState().savedVersion, 0);
  assert.equal(session.getState().error.message, "disk unavailable");
});

test("three quick edits persist the newest snapshot after the in-flight request", async () => {
  const { requests, session } = harness();
  session.edit({ body: "A" });
  const saving = session.save();
  await tick();
  session.edit({ body: "B" });
  session.edit({ body: "C" });

  requests[0].pending.resolve();
  await tick();
  assert.equal(requests.length, 2);
  assert.equal(requests[1].snapshot.body, "C");
  requests[1].pending.resolve();
  await saving;
  assert.equal(session.getState().dirty, false);
});

test("a late callback from an old chapter cannot change the new context", async () => {
  const { requests, session } = harness();
  session.edit({ body: "old chapter" });
  const saving = session.save();
  await tick();

  session.replaceContext("chapter-b", { body: "new chapter" });
  requests[0].pending.resolve();
  await saving;

  assert.equal(session.getState().chapterId, "chapter-b");
  assert.equal(session.getState().dirty, false);
  assert.equal(session.getState().savedVersion, 0);
  assert.equal(session.getState().error, null);
});
