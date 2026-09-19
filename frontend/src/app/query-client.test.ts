import { describe, expect, it } from "vitest";
import { createQueryClient } from "./query-client";

describe("createQueryClient", () => {
  // 这条断言拦的是**整类**假差异：挂载即取数是 React Query 的默认行为，而旧版只在明确的
  // 动作上取数。任何组件的重新挂载（面板切换、条件渲染、抽屉）只要发生在 staleTime
  // 过期之后就会多打一次请求——请求发得对、数据也对，只是多发了一次，
  // 在 oracle 里表现为逐位比对整体错位，极难定位到「多了一次 mount 取数」。
  it("默认不在挂载时重取（旧版只在明确动作上取数）", () => {
    expect(createQueryClient().getDefaultOptions().queries?.refetchOnMount).toBe(false);
  });

  it("默认不重试、不在窗口聚焦时重取", () => {
    const queries = createQueryClient().getDefaultOptions().queries;
    expect(queries?.retry).toBe(false);
    expect(queries?.refetchOnWindowFocus).toBe(false);
  });
});
