import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

// service 层整体被替换成记录器：本文件要断言的是**请求序列**（谁重取、谁不重取），
// 不是 URL 拼装——URL 那部分由 project-service.test.ts 逐字钉住。
// 用 `vi.hoisted` 是因为 `vi.mock` 的工厂会被提升到 import 之前。
const service = vi.hoisted(() => ({
  listProjects: vi.fn(),
  createProject: vi.fn(),
  claimProject: vi.fn(),
  updateProject: vi.fn(),
  deleteProject: vi.fn(),
  listNotes: vi.fn(),
}));

vi.mock("@app/services/project-service", () => ({ createProjectService: () => service }));
vi.mock("@app/services/document-service", () => ({ createDocumentService: () => ({}) }));

import {
  useClaimProject,
  useCreateProject,
  useDeleteProject,
  useProjects,
  useSaveProject,
} from "./hooks";

/**
 * 项目目录的「本地更新 vs 重取」分界。
 *
 * 依据是冻结旧版的分界（逐条对齐，源码位置写在 hooks.ts 的注释里）：
 * 创建/认领/保存只改内存里那份数组（app.js:2725-2726、:2825-2831、:6304），
 * **只有删除**才 `loadStoryProjects()`（app.js:6343）。
 *
 * 为什么必须钉住：在另外三个动作上重取，会多打一条 `GET /api/story/projects`
 * （这个 mock 里 `listProjects` 就是那条请求的唯一来源），oracle 会把它报成
 * 「新版发出了旧版没有的请求」——一条真实、可复现的行为偏离。
 */
describe("项目 mutation 的重取分界", () => {
  let client: QueryClient;

  function wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  }

  function renderWorkspace() {
    return renderHook(
      () => ({
        projects: useProjects(),
        create: useCreateProject(),
        claim: useClaimProject(),
        save: useSaveProject(),
        remove: useDeleteProject(),
      }),
      { wrapper },
    );
  }

  beforeEach(() => {
    localStorage.clear();
    // **项目名一律是 ASCII**（gamma/alpha/beta）。排序键是名称的不带 locale 参数
    // `localeCompare`（`hooks.ts:164`/`:182`，逐字对齐 `app.js:2726`/`:2826`），
    // 中文名在中文机器与 CI（ubuntu-latest，默认 en-US）上排出来的顺序**是反的**，
    // 会让本 describe 只在一种 locale 下绿。id 保留中文形态（它不是排序键）。
    service.listProjects.mockReset().mockResolvedValue({
      projects: [{ id: "default", name: "gamma" }],
      unclaimed_projects: [{ id: "旧作.v1", has_story_data: true }],
    });
    service.createProject.mockReset().mockResolvedValue({ id: "novel", name: "alpha" });
    service.claimProject.mockReset().mockResolvedValue({ id: "旧作.v1", name: "beta" });
    service.updateProject.mockReset().mockResolvedValue({ id: "default", name: "改名" });
    service.deleteProject.mockReset().mockResolvedValue({});
    client = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: 30_000 } },
    });
  });

  it("创建/认领/保存只就地更新缓存，不重取项目目录；删除才重取", async () => {
    const { result } = renderWorkspace();
    await waitFor(() => expect(result.current.projects.data).toBeTruthy());
    // 挂载时的那一次取数，也是本用例里「重取」的计数基线。
    expect(service.listProjects).toHaveBeenCalledTimes(1);

    // ── 创建：append + 按名称排序（旧版 app.js:2725-2726），不重取 ──────────────
    await act(async () => {
      await result.current.create.mutateAsync({ project_id: "novel", name: "alpha" });
    });
    // 排序键是**名称**的 localeCompare（"alpha" < "gamma"），与旧版的 sort 逐字一致——
    // 不是创建先后的 append 顺序（那会是 default 在前）。
    await waitFor(() =>
      expect(result.current.projects.data?.projects.map((project) => project.id)).toEqual([
        "novel",
        "default",
      ]),
    );
    expect(service.listProjects, "创建项目不得触发 GET /api/story/projects").toHaveBeenCalledTimes(1);

    // ── 认领：append + 排序，并从 unclaimed 里 filter 掉（旧版 app.js:2825-2831）──
    await act(async () => {
      await result.current.claim.mutateAsync({ project_id: "旧作.v1", name: "beta" });
    });
    expect(service.claimProject).toHaveBeenCalledWith("旧作.v1", { name: "beta", description: "" });
    await waitFor(() =>
      expect(result.current.projects.data?.projects.map((project) => project.id)).toEqual([
        "novel",
        "旧作.v1",
        "default",
      ]),
    );
    expect(result.current.projects.data?.unclaimed_projects).toEqual([]);
    expect(service.listProjects, "认领项目不得触发 GET /api/story/projects").toHaveBeenCalledTimes(1);

    // ── 保存：按 id 就地替换那一条（旧版 app.js:6304），不重取 ──────────────────
    await act(async () => {
      await result.current.save.mutateAsync({ projectId: "default", name: "改名" });
    });
    expect(service.updateProject).toHaveBeenCalledWith("default", { name: "改名", description: "" });
    await waitFor(() =>
      expect(
        result.current.projects.data?.projects.find((project) => project.id === "default")?.name,
      ).toBe("改名"),
    );
    expect(service.listProjects, "保存项目详情不得触发 GET /api/story/projects").toHaveBeenCalledTimes(1);

    // ── 删除：唯一的重取点（旧版 app.js:6343）────────────────────────────────
    await act(async () => {
      await result.current.remove.mutateAsync("default");
    });
    await waitFor(() => expect(service.listProjects).toHaveBeenCalledTimes(2));
    expect(service.deleteProject).toHaveBeenCalledWith("default");
  });
});
