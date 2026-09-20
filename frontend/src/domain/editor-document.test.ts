import { describe, expect, it, vi } from "vitest";
import {
  beginEditorDocumentSave,
  completeEditorDocumentSave,
  createEditorDocument,
  createEditorDocumentStore,
  failEditorDocumentSave,
  replaceEditorDocument,
  setEditorDocumentViewState,
  updateEditorDocument,
} from "./editor-document";

/**
 * 搬运自 `frontend/editor-document.test.js` 的唯一一条用例（原文保留），
 * 并补齐旧测试**零覆盖**的 4 个导出与 3 处分支。
 *
 * 覆盖表（每条断言都能被一个具体错误实现打红，写在用例里）：
 * - 旧测试：`createEditorDocument` / `updateEditorDocument` / `beginEditorDocumentSave` /
 *   `completeEditorDocumentSave` 的**迟到响应**分支；
 * - 新增：CAS 的 documentRefId 分支与 editVersion 分支、`replaceEditorDocument`（含默认
 *   sourceRevision）、`setEditorDocumentViewState`（部分合并）、`failEditorDocumentSave`
 *   （含 `error` 缺省兜底）、`createEditorDocumentStore` 的全部方法、以及
 *   `clone`/`normalizeViewState`/`snapshotsEqual` 三个私有辅助的**可达分支**。
 */
describe("editor-document", () => {
  it("作者草稿与已保存版本分离：迟到保存不得覆盖更新的草稿（旧测试原文）", () => {
    const initial = createEditorDocument({
      documentRefId: "note:第一章.md",
      chapterId: "chapter-1",
      snapshot: { body: "初稿" },
      sourceRevision: "rev-1",
    });
    const changed = updateEditorDocument(initial, { body: "修改中" }, { selectionStart: 2 });
    const { state: saving, request } = beginEditorDocumentSave(changed);
    const newer = updateEditorDocument(saving, { body: "更新后的修改" });

    const ignored = completeEditorDocumentSave(newer, request, "rev-2");
    expect(ignored.dirty).toBe(true);
    expect(ignored.snapshot.body).toBe("更新后的修改");

    const completed = completeEditorDocumentSave(saving, request, "rev-2");
    expect(completed.dirty).toBe(false);
    expect(completed.sourceRevision).toBe("rev-2");
    expect(completed.committedSnapshot.body).toBe("修改中");
  });

  it("CAS 早退：documentRefId 不匹配的响应被原样丢弃", () => {
    const state = updateEditorDocument(
      createEditorDocument({ documentRefId: "a", chapterId: "c", snapshot: { body: "x" } }),
      { body: "y" },
    );
    const { request } = beginEditorDocumentSave(state);
    const foreign = { ...request, documentRefId: "b" };
    // 恒真防护：**同一个** request 打回同一份 state 必须被接受，否则下面那条
    // 「原样返回」的断言可能只是碰巧成立（实现若永远返回入参也会绿）。
    expect(completeEditorDocumentSave(state, request, "rev-9").committedSnapshot.body).toBe("y");
    expect(completeEditorDocumentSave(state, foreign, "rev-9")).toBe(state);
  });

  it("CAS 早退：documentRefId 相同但 editVersion 落后（保存期间作者又打字）也被丢弃", () => {
    const state = updateEditorDocument(
      createEditorDocument({ documentRefId: "a", chapterId: "c", snapshot: { body: "x" } }),
      { body: "y" },
    );
    const { request } = beginEditorDocumentSave(state);
    // 同一篇文档、同一个 documentRefId，但草稿已经前进到 editVersion+1。
    const newer = updateEditorDocument(state, { body: "z" });
    expect(completeEditorDocumentSave(newer, request, "rev-9")).toBe(newer);
    // 反向对照：把 editVersion 拉到当前值，同一份 request 立刻被接受——
    // 证明上面的拒绝确实由 editVersion 判定，而不是「所有 request 都被拒」。
    const aligned = { ...request, editVersion: newer.editVersion };
    expect(completeEditorDocumentSave(newer, aligned, "rev-9").committedSnapshot.body).toBe("y");
  });

  it("replace 重置版本与脏标记，并保留 viewState（可传入覆盖）", () => {
    const state = updateEditorDocument(
      createEditorDocument({ documentRefId: "a", chapterId: "c", snapshot: { body: "x" } }),
      { body: "y" },
      { scrollTop: 120 },
    );
    const replaced = replaceEditorDocument(state, { body: "服务端版本" }, { sourceRevision: "rev-3" });
    expect(replaced.dirty).toBe(false);
    expect(replaced.editVersion).toBe(0);
    expect(replaced.savedVersion).toBe(0);
    expect(replaced.committedSnapshot.body).toBe("服务端版本");
    expect(replaced.sourceRevision).toBe("rev-3");
    expect(replaced.viewState.scrollTop).toBe(120);
  });

  it("replace 不传 sourceRevision 时沿用当前 revision，空串归一为 null", () => {
    const state = createEditorDocument({
      documentRefId: "a",
      chapterId: "c",
      snapshot: { body: "x" },
      sourceRevision: "rev-1",
    });
    // 默认参数分支：漏了 `sourceRevision = documentState.sourceRevision` 会把它抹成 null。
    expect(replaceEditorDocument(state, { body: "y" }).sourceRevision).toBe("rev-1");
    expect(replaceEditorDocument(state, { body: "y" }, { sourceRevision: "" }).sourceRevision).toBe(null);
  });

  it("viewState 与 composition 标志各自独立更新", () => {
    const base = createEditorDocument({ documentRefId: "a", chapterId: "c", snapshot: { body: "x" } });
    expect(setEditorDocumentViewState(base, { selectionStart: 3 }).viewState.selectionStart).toBe(3);
    const composing = updateEditorDocument(base, { body: "输入法合成中" }, {}, { compositionActive: true });
    expect(composing.compositionActive).toBe(true);
  });

  it("setViewState 合并而不是替换：未传的字段保持原值", () => {
    const base = setEditorDocumentViewState(
      createEditorDocument({ documentRefId: "a", chapterId: "c", snapshot: { body: "x" }, viewState: { selectionStart: 4, selectionEnd: 6, scrollTop: 30 } }),
      { selectionEnd: 9 },
    );
    // 若实现整份替换（`viewState: normalizeViewState(viewState)`），selectionStart 会归 0。
    expect(base.viewState).toEqual({ selectionStart: 4, selectionEnd: 9, scrollTop: 30 });
  });

  it("normalizeViewState 把负数与非有限值归零（NaN / 负数 / 缺字段三条路径）", () => {
    const state = setEditorDocumentViewState(
      createEditorDocument({ documentRefId: "a", chapterId: "c", snapshot: { body: "x" } }),
      { selectionStart: -5, selectionEnd: Number.NaN, scrollTop: Number.POSITIVE_INFINITY },
    );
    // 去掉 `Number.isFinite` 守卫会留下 NaN/Infinity；去掉 `Math.max(0, …)` 会留下 -5。
    expect(state.viewState).toEqual({ selectionStart: 0, selectionEnd: 0, scrollTop: 0 });
  });

  it("编辑回已保存的内容时 dirty 回到 false（snapshotsEqual 的正向分支）", () => {
    const initial = createEditorDocument({ documentRefId: "a", chapterId: "c", snapshot: { body: "x" } });
    const changed = updateEditorDocument(initial, { body: "y" });
    expect(changed.dirty).toBe(true);
    // 撤销回原稿：`dirty` 必须重新变成 false（写死 `dirty: true` 的实现会红）。
    expect(updateEditorDocument(changed, { body: "x" }).dirty).toBe(false);
    // 且 editVersion 仍然递增：它记录的是「草稿被动过几次」，不是「是否脏」。
    expect(updateEditorDocument(changed, { body: "x" }).editVersion).toBe(2);
  });

  it("保存失败保留脏状态与错误，不伪造成功", () => {
    const state = updateEditorDocument(
      createEditorDocument({ documentRefId: "a", chapterId: "c", snapshot: { body: "x" } }),
      { body: "y" },
    );
    const failed = failEditorDocumentSave({ ...beginEditorDocumentSave(state).state }, new Error("断网"));
    expect(failed.saving).toBe(false);
    expect(failed.saveError?.message).toBe("断网");
    expect(failed.dirty).toBe(true);
  });

  it("保存失败不给错误时用兜底 Error（不能留下 saveError === null 的假失败态）", () => {
    const state = createEditorDocument({ documentRefId: "a", chapterId: "c", snapshot: { body: "x" } });
    const { state: saving } = beginEditorDocumentSave(state);
    const failed = failEditorDocumentSave(saving, undefined);
    expect(failed.saving).toBe(false);
    expect(failed.saveError).toBeInstanceOf(Error);
    expect(failed.saveError?.message).toBe("保存失败");
  });

  it("complete 不传 revision 时保留文档原有 revision（默认参数分支）", () => {
    const state = updateEditorDocument(
      createEditorDocument({ documentRefId: "a", chapterId: "c", snapshot: { body: "x" }, sourceRevision: "rev-1" }),
      { body: "y" },
    );
    const { request } = beginEditorDocumentSave(state);
    // 省略第三个参数：若实现把默认值写成 null，sourceRevision 会被抹掉。
    expect(completeEditorDocumentSave(state, request).sourceRevision).toBe("rev-1");
    expect(completeEditorDocumentSave(state, request, "").sourceRevision).toBe(null);
  });

  it("createEditorDocument 缺 documentRefId / chapterId 时抛错，而不是造一份无身份的文档", () => {
    expect(() => createEditorDocument({ chapterId: "c" })).toThrow();
    expect(() => createEditorDocument({ documentRefId: "a" })).toThrow();
    expect(() => createEditorDocument()).toThrow();
    // 空串也是缺：`!documentRefId` 判定而不是 `=== undefined`。
    expect(() => createEditorDocument({ documentRefId: "", chapterId: "c" })).toThrow();
  });

  it("createEditorDocument 把 id 收窄成字符串、sourceRevision 空串归一为 null", () => {
    const state = createEditorDocument({
      documentRefId: 7 as unknown as string,
      chapterId: "c",
      snapshot: { body: "x" },
      sourceRevision: "",
    });
    expect(state.documentRefId).toBe("7");
    expect(state.chapterId).toBe("c");
    expect(state.sourceRevision).toBe(null);
    // 初始快照与已提交快照是**两份**独立副本：共享引用会让「编辑草稿」顺带改掉已保存版本，
    // 于是 dirty 永远算不出来。
    state.snapshot.body = "改了";
    expect(state.committedSnapshot.body).toBe("x");
  });

  it("没有 structuredClone 时回落到 JSON 深拷贝，两份快照仍然互不影响", () => {
    vi.stubGlobal("structuredClone", undefined);
    try {
      const state = createEditorDocument({ documentRefId: "a", chapterId: "c", snapshot: { body: "x" } });
      // 回落实现若写成 `return value`（同一个引用），下面两行会同时红。
      expect(state.snapshot).toEqual({ body: "x" });
      state.snapshot.body = "改了";
      expect(state.committedSnapshot.body).toBe("x");
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("store 按 documentRefId 复用同一份文档状态", () => {
    const store = createEditorDocumentStore();
    const first = store.open({ documentRefId: "a", chapterId: "c", snapshot: { body: "x" } });
    expect(store.open({ documentRefId: "a", chapterId: "c", snapshot: { body: "别的" } })).toBe(first);
    expect(() => store.update("nope", { body: "y" })).toThrow();
    expect(store.values()).toHaveLength(1);
    expect(store.remove("a")).toBe(true);
    expect(store.get("a")).toBeNull();
  });

  it("store 的其余出入口：has / setViewState / replace / set / remove 未知键", () => {
    const store = createEditorDocumentStore();
    expect(store.has("a")).toBe(false);
    // 未知键：`setViewState` 返回 null（读路径，不该抛），`replace` 抛（写路径，静默吞掉会造出幽灵文档）。
    expect(store.setViewState("a", { scrollTop: 10 })).toBeNull();
    expect(() => store.replace("a", { body: "y" })).toThrow();

    store.open({ documentRefId: "a", chapterId: "c", snapshot: { body: "x" } });
    expect(store.has("a")).toBe(true);
    expect(store.setViewState("a", { scrollTop: 10 })?.viewState.scrollTop).toBe(10);
    expect(store.get("a")?.viewState.scrollTop).toBe(10);
    expect(store.replace("a", { body: "服务端" }, { sourceRevision: "rev-2" })?.sourceRevision).toBe("rev-2");
    expect(store.update("a", { body: "y" })?.dirty).toBe(true);

    // `set(null)` 是显式的「什么都不做」，返回 null 且不改动已有状态。
    expect(store.set("a", null)).toBeNull();
    expect(store.get("a")?.snapshot.body).toBe("y");
    expect(store.set("a", { ...store.get("a")!, snapshot: { body: "直接写" } })?.snapshot.body).toBe("直接写");
    expect(store.remove("a")).toBe(true);
    // 已删掉的键再删一次：delete 返回 false，不能谎报成功。
    expect(store.remove("a")).toBe(false);
    expect(store.values()).toHaveLength(0);
  });
});
