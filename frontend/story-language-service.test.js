import test from "node:test";
import assert from "node:assert/strict";

import { analyzeSemanticDocument } from "./story-language-service.js";

const entities = [
  {
    id: "entity-shen",
    project_id: "project-1",
    type: "character",
    name: "沈遥",
    aliases: ["小遥"],
    status: "active",
  },
  {
    id: "entity-gu-1",
    project_id: "project-1",
    type: "character",
    name: "顾宁",
    aliases: ["宁姐"],
    status: "active",
  },
  {
    id: "entity-port",
    project_id: "project-1",
    type: "location",
    name: "旧码头",
    aliases: [],
    status: "active",
  },
  {
    id: "entity-archived",
    project_id: "project-1",
    type: "character",
    name: "封存人物",
    aliases: [],
    status: "archived",
  },
  {
    id: "entity-gu-2",
    project_id: "project-1",
    type: "character",
    name: "顾宁",
    aliases: [],
    status: "active",
  },
  {
    id: "entity-foreign",
    project_id: "project-2",
    type: "character",
    name: "跨项目人物",
    aliases: [],
    status: "active",
  },
];

function analyze(body, options = {}) {
  return analyzeSemanticDocument({
    projectId: "project-1",
    documentId: "chapter:ch-001",
    documentRevision: "rev-7",
    canonCommitId: "commit-3",
    text: body,
    entities,
    ...options,
  });
}

test("解析显式 StoryLink、别名和标题，并返回可定位范围", () => {
  const result = analyze("# 雨停之前\n\n[[人物/entity-shen|沈遥]] 在 [[地点/旧码头]] 等待 [[人物/宁姐]]。\n");

  assert.equal(result.snapshot.documentRevision, "rev-7");
  assert.equal(result.snapshot.canonCommitId, "commit-3");
  assert.equal(result.symbols.filter((symbol) => symbol.kind === "heading").length, 1);
  assert.deepEqual(result.references.map((reference) => reference.entityId), [
    "entity-shen",
    "entity-port",
    "entity-gu-1",
  ]);
  assert.deepEqual(result.tokens.map((token) => token.type), ["character", "location", "character"]);
  assert.equal(result.diagnostics.length, 0);
  assert.equal(result.references[0].state, "confirmed");
  assert.equal(result.references[0].labelStart, 25);
  assert.equal(result.references[0].labelEnd, 27);
});

test("未解析、归档和同名 StoryLink 只产生诊断，不绑定错误对象", () => {
  const result = analyze("[[人物/不存在]] [[人物/封存人物]] [[人物/顾宁]]");

  assert.deepEqual(result.references.map((reference) => reference.state), ["unresolved", "stale", "ambiguous"]);
  assert.deepEqual(result.diagnostics.map((diagnostic) => diagnostic.code), [
    "unresolved_reference",
    "stale_reference",
    "ambiguous_reference",
  ]);
  assert.equal(result.references[2].entityId, null);
  assert.equal(result.diagnostics[2].severity, "warning");
});

test("类型前缀和项目边界会被校验，指纹随正文或版本变化", () => {
  const typeMismatch = analyze("[[地点/entity-shen|沈遥]] [[entity-foreign|跨项目人物]]");
  const changed = analyze("[[人物/entity-shen|沈遥]]", { documentRevision: "rev-8" });

  assert.equal(typeMismatch.references[0].state, "invalid");
  assert.equal(typeMismatch.diagnostics[0].code, "type_mismatch");
  assert.equal(typeMismatch.references[1].state, "unresolved");
  assert.equal(typeMismatch.diagnostics[1].code, "unresolved_reference");
  assert.notEqual(typeMismatch.snapshot.inputFingerprint, changed.snapshot.inputFingerprint);
  assert.equal(typeMismatch.snapshot.projectId, "project-1");
});
