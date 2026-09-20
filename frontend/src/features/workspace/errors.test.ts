import { describe, expect, it } from "vitest";
import { serverMessage } from "./errors";
import { ApiError } from "@app/services/api-client";

describe("serverMessage", () => {
  /**
   * 这条断言防的正是「只读 `error.message` 拿到泛化文案」。
   *
   * 本仓后端用 FastAPI 的 `HTTPException(detail=...)`，错误体是 `{detail: "…"}`，
   * 而 `api-client` 只从 `code`/`message` 两个字段取文案（它是在测试里用真实 `ApiError`
   * 构造的，见下）。于是 `error.message` 会是 `StoryIDE API request failed (400)`——
   * 用户读不到「Both oldPath and newPath required」这类真正有用的文案。
   */
  it("解出 FastAPI 的 {detail} 文案，而不是 api-client 的泛化 message", () => {
    const error = new ApiError(400, "StoryIDE API request failed (400)", null, {
      detail: "Both oldPath and newPath required",
    });
    expect(serverMessage(error)).toBe("Both oldPath and newPath required");
  });

  it("detail 存在时优先于 message（两者不同也要取 detail）", () => {
    const error = new ApiError(409, "泛化文案", "folder_exists", { detail: "Folder already exists" });
    expect(serverMessage(error)).toBe("Folder already exists");
  });

  it("detail 不是非空字符串时回落到 message", () => {
    expect(serverMessage(new ApiError(500, "泛化文案", null, { detail: "" }))).toBe("泛化文案");
    expect(serverMessage(new ApiError(500, "泛化文案", null, { detail: { nested: true } }))).toBe("泛化文案");
    expect(serverMessage(new ApiError(500, "泛化文案", null, null))).toBe("泛化文案");
    // 错误体不是对象（api-client 在非 JSON 响应时会把纯文本塞进 details）。
    expect(serverMessage(new ApiError(500, "泛化文案", null, "plain text"))).toBe("泛化文案");
  });

  it("非 ApiError 的错误取 message；未知值给空串", () => {
    expect(serverMessage(new Error("boom"))).toBe("boom");
    expect(serverMessage(undefined)).toBe("");
    expect(serverMessage(null)).toBe("");
    expect(serverMessage("字符串错误")).toBe("");
  });
});
