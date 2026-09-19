import assert from "node:assert/strict";
import test from "node:test";

import { analyzeSemanticDocument } from "./story-language-service.js";

test("semantic service resolves explicit CJK story links without auto-linking prose", () => {
  const result = analyzeSemanticDocument({
    projectId: "alpha",
    documentId: "chapter-1",
    documentRevision: "rev-1",
    text: "顾宁走进灯塔。[[ent-1|顾宁]] [[不存在]]",
    entities: [
      {
        id: "ent-1",
        project_id: "alpha",
        kind: "character",
        name: "顾宁",
      },
    ],
  });

  assert.equal(result.references.length, 2);
  assert.equal(result.references[0].state, "confirmed");
  assert.equal(result.references[1].state, "unresolved");
  assert.equal(result.diagnostics[0].code, "unresolved_reference");
  assert.equal(result.snapshot.projectId, "alpha");
  assert.equal(result.snapshot.documentRevision, "rev-1");
  assert.equal(result.symbols.length, 0);
});

test("semantic service exposes headings and ambiguous links as navigable diagnostics", () => {
  const result = analyzeSemanticDocument({
    projectId: "alpha",
    text: "# 第一章\n\n[[顾宁]]",
    entities: [
      { id: "one", project_id: "alpha", kind: "character", name: "顾宁" },
      { id: "two", project_id: "alpha", kind: "character", aliases: ["顾宁"], name: "宁顾" },
    ],
  });

  assert.equal(result.symbols[0].label, "第一章");
  assert.equal(result.references[0].state, "ambiguous");
  assert.equal(result.diagnostics[0].severity, "warning");
});

test("semantic service finds confirmed entity mentions without touching markdown structures", () => {
  const text = [
    "---",
    "pov: 顾宁",
    "---",
    "",
    "顾宁走进灯塔，阿宁回头。",
    "`顾宁`",
    "```",
    "顾宁和灯塔",
    "```",
    "<!-- 顾宁 -->",
    "[[hero|顾宁]]",
  ].join("\n");

  const result = analyzeSemanticDocument({
    projectId: "alpha",
    documentId: "chapter-1",
    text,
    entities: [
      { id: "hero", project_id: "alpha", kind: "character", name: "顾宁", aliases: ["阿宁"] },
      { id: "lighthouse", project_id: "alpha", kind: "place", name: "灯塔" },
    ],
  });

  assert.deepEqual(result.mentions.map((mention) => ({
    label: mention.label,
    entityId: mention.entityId,
    entityType: mention.entityType,
    source: mention.source,
    state: mention.state,
  })), [
    { label: "顾宁", entityId: "hero", entityType: "character", source: "canonical_name", state: "confirmed" },
    { label: "灯塔", entityId: "lighthouse", entityType: "place", source: "canonical_name", state: "confirmed" },
    { label: "阿宁", entityId: "hero", entityType: "character", source: "alias", state: "confirmed" },
  ]);
  for (const mention of result.mentions) {
    assert.equal(text.slice(mention.start, mention.end), mention.label);
  }
  assert.deepEqual(result.mentionStats, {
    total: 3,
    confirmed: 3,
    ambiguous: 0,
    stale: 0,
    byType: { character: 2, place: 1 },
    entityCount: 2,
  });
  assert.equal(result.references.length, 1);
});

test("semantic service chooses longest mentions and preserves ambiguity", () => {
  const result = analyzeSemanticDocument({
    projectId: "alpha",
    text: "东港码头起雾了。顾宁没有回答。",
    entities: [
      { id: "harbor", project_id: "alpha", kind: "place", name: "东港" },
      { id: "pier", project_id: "alpha", kind: "place", name: "东港码头" },
      { id: "one", project_id: "alpha", kind: "character", name: "顾宁" },
      { id: "two", project_id: "alpha", kind: "character", aliases: ["顾宁"], name: "宁顾" },
    ],
  });

  assert.deepEqual(result.mentions.map((mention) => mention.label), ["东港码头", "顾宁"]);
  assert.equal(result.mentions[0].entityId, "pier");
  assert.equal(result.mentions[0].state, "confirmed");
  assert.equal(result.mentions[1].entityId, null);
  assert.equal(result.mentions[1].state, "ambiguous");
  assert.deepEqual(result.mentions[1].candidateEntityIds, ["one", "two"]);
  assert.equal(result.mentionStats.ambiguous, 1);
});

test("semantic service keeps archived mentions visible and never crosses project boundaries", () => {
  const text = "😀顾宁回头。顾宁仍在灯下。林。";
  const result = analyzeSemanticDocument({
    projectId: "alpha",
    text,
    entities: [
      { id: "archived", project_id: "alpha", kind: "character", name: "顾宁", status: "archived" },
      { id: "foreign", project_id: "beta", kind: "character", name: "灯下" },
      { id: "one-char", project_id: "alpha", kind: "character", name: "林" },
    ],
  });

  assert.equal(result.mentions.length, 2);
  assert.deepEqual(result.mentions.map((mention) => ({
    label: mention.label,
    state: mention.state,
    entityId: mention.entityId,
  })), [
    { label: "顾宁", state: "stale", entityId: "archived" },
    { label: "顾宁", state: "stale", entityId: "archived" },
  ]);
  for (const mention of result.mentions) {
    assert.equal(text.slice(mention.start, mention.end), mention.label);
  }
  assert.equal(result.mentionStats.stale, 2);
});
