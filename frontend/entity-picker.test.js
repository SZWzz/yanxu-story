import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { entityOptionLabel, normalizeEntityOptions } from "./entity-picker.js";

test("entity picker normalizes API envelopes and preserves stable option metadata", () => {
  const options = normalizeEntityOptions({ entities: [{ id: "entity-1", name: "顾宁", type: "character", aliases: ["宁姐"] }] });
  assert.equal(options[0].id, "entity-1");
  assert.equal(entityOptionLabel(options[0]), "顾宁 · character · 宁姐");
});

test("entity picker returns an empty list for malformed results", () => {
  assert.deepEqual(normalizeEntityOptions({}), []);
  assert.deepEqual(normalizeEntityOptions(null), []);
});

test("setup associations submit stable IDs instead of only display names", async () => {
  const app = await readFile(new URL("./app.js", import.meta.url), "utf8");

  assert.match(app, /data-setup-picker/);
  assert.match(app, /from_entity_id/);
  assert.match(app, /to_entity_id/);
  assert.match(app, /pov_entity_id/);
  assert.match(app, /pov_entity_id: payload\.pov_entity_id/);
});

test("chapter editor preserves the POV entity ID when saving", async () => {
  const app = await readFile(new URL("./app.js", import.meta.url), "utf8");

  assert.match(app, /#f-pov-picker/);
  assert.match(app, /currentChapterPovEntityId/);
  assert.match(app, /pov_entity_id: currentChapterPovEntityId/);
  assert.match(app, /pov_entity_id: payload\.pov_entity_id/);
});
