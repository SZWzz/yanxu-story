import test from "node:test";
import assert from "node:assert/strict";

const { createSettingsStore, sanitizeSettings } = await import("./settings-store.ts");

test("settings store strips provider secrets before values enter the browser store", () => {
  assert.deepEqual(sanitizeSettings({ provider: "openai", api_key: "secret", nested: { token: "hidden" }, theme: "light" }), {
    provider: "openai",
    nested: {},
    theme: "light",
  });
});

test("settings store preserves a newer draft when a save response returns late", () => {
  const store = createSettingsStore({ theme: "light", fontSize: 14 });
  store.edit({ theme: "dark" });
  const first = store.beginSave();
  store.edit({ theme: "sepia" });
  assert.equal(store.completeSave(first, { theme: "dark", fontSize: 14 }), false);
  assert.equal(store.getSnapshot().draft.theme, "sepia");
  assert.equal(store.getSnapshot().status, "dirty");
});
