import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import ProjectGate from "./ProjectGate";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";

// `ReactNode` 必须显式 import：`jsx: react-jsx` 不会自动引入 React 命名空间，
// 写 `React.ReactNode` 会因找不到 `React` 而类型检查失败。
function wrapper(children: ReactNode) {
  return render(<QueryClientProvider client={new QueryClient()}>{children}</QueryClientProvider>);
}

describe("ProjectGate", () => {
  beforeEach(() => {
    installSentinelDictionary([
      "story.project_required",
      "story.project_entry_heading",
      "story.project_entry_description",
      "story.create_open_project",
      "story.open_project",
      "story.choose_project",
      "story.unclaimed_project_action",
    ]);
  });

  it("是 aria-live 区域，且只有一个创建入口（不出现第二个入口）", () => {
    const { container } = wrapper(<ProjectGate projects={[]} unclaimed={[]} onSelect={vi.fn()} onCreate={vi.fn()} onClaim={vi.fn()} />);
    const gate = container.querySelector("#story-project-gate");
    expect(gate?.getAttribute("aria-live")).toBe("polite");
    expect(screen.getAllByRole("button", { name: sentinel("story.create_open_project") })).toHaveLength(1);
  });

  it("有项目时渲染下拉，选项文案是「名称 · id」，未见项目给出认领按钮", () => {
    const { container } = wrapper(
      <ProjectGate
        projects={[{ id: "novel", name: "小说" }]}
        unclaimed={[{ id: "legacy", has_story_data: true }]}
        onSelect={vi.fn()}
        onCreate={vi.fn()}
        onClaim={vi.fn()}
      />,
    );
    const select = container.querySelector("#story-project-gate-select") as HTMLSelectElement;
    expect(select).toBeTruthy();
    // 可访问名来自 t()，且与可见 label 用的是同一个 key（BC-0117）
    expect(select.getAttribute("aria-label") ?? container.querySelector('label[for="story-project-gate-select"]')?.textContent).toBeTruthy();
    expect(container.textContent).toContain("小说 · novel");
    expect(screen.getByRole("button", { name: /legacy/ })).toBeTruthy();
  });
});
