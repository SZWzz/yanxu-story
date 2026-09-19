import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ProjectCreator from "./ProjectCreator";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";

const KEYS = [
  "story.project_entry_heading", "story.project_entry_description", "story.project_id",
  "story.project_id_hint", "story.project_id_help", "story.new_project_name",
  "story.project_name_hint", "story.description_optional", "story.project_description_hint",
  "story.create_open_project", "story.claim_open_project", "common.cancel",
];

describe("ProjectCreator", () => {
  beforeEach(() => installSentinelDictionary(KEYS));

  it("三个字段都带 label 与 aria-label，id 字段受 pattern 约束", () => {
    const { container } = render(<ProjectCreator mode="create" onSubmit={vi.fn()} onCancel={vi.fn()} />);
    const id = container.querySelector("#story-project-setup-id") as HTMLInputElement;
    expect(id.getAttribute("pattern")).toBe("[A-Za-z0-9][A-Za-z0-9._-]{0,63}");
    expect(id.required).toBe(true);
    expect(container.querySelector("#story-project-setup-name")).toBeTruthy();
    expect(container.querySelector("#story-project-setup-description")).toBeTruthy();
    expect(container.querySelector("label[for='story-project-setup-id']")).toBeTruthy();
  });

  it("认领模式下 id 只读、提交按钮文案取 claim 的 key", () => {
    const { container } = render(
      <ProjectCreator mode="claim" projectId="legacy" onSubmit={vi.fn()} onCancel={vi.fn()} />,
    );
    const id = container.querySelector("#story-project-setup-id") as HTMLInputElement;
    expect(id.readOnly).toBe(true);
    expect(id.value).toBe("legacy");
    expect(screen.getByRole("button", { name: sentinel("story.claim_open_project") })).toBeTruthy();
  });

  it("空名称不提交，并在 role=alert 的错误槽里给出文案", () => {
    const onSubmit = vi.fn();
    const { container } = render(<ProjectCreator mode="create" onSubmit={onSubmit} onCancel={vi.fn()} />);
    fireEvent.change(container.querySelector("#story-project-setup-id")!, { target: { value: "novel" } });
    fireEvent.submit(container.querySelector("form")!);
    expect(onSubmit).not.toHaveBeenCalled();
    expect(container.querySelector("[role='alert']")?.textContent).toBeTruthy();
  });

  // 认领的 id 由服务端/URL 决定、输入框只读，因此**不能**拿创建模式的 id pattern 去卡它：
  // 旧版 `claimStoryProject` 只看名称非空（app.js:2810-2816），且 HTML 的 `pattern` 对
  // readonly 输入不参与约束校验。照搬校验会让中文目录名的隐式项目永远认领不了。
  it("认领模式不校验 id pattern：中文/含点目录名照样能提交", () => {
    const onSubmit = vi.fn();
    const { container } = render(
      <ProjectCreator mode="claim" projectId="我的小说.v2" onSubmit={onSubmit} onCancel={vi.fn()} />,
    );
    fireEvent.change(container.querySelector("#story-project-setup-name")!, { target: { value: "我的小说" } });
    fireEvent.submit(container.querySelector("form")!);
    expect(onSubmit).toHaveBeenCalledWith({
      project_id: "我的小说.v2",
      name: "我的小说",
      description: "",
    });
    expect(container.querySelector("[role='alert']")).toBeNull();
  });

  it("认领模式仍要求名称非空", () => {
    const onSubmit = vi.fn();
    const { container } = render(
      <ProjectCreator mode="claim" projectId="我的小说" onSubmit={onSubmit} onCancel={vi.fn()} />,
    );
    fireEvent.submit(container.querySelector("form")!);
    expect(onSubmit).not.toHaveBeenCalled();
    expect(container.querySelector("[role='alert']")?.textContent).toBeTruthy();
  });

  it("同一个 id 在创建模式下仍被拒（认领的放宽不外溢到创建）", () => {
    const onSubmit = vi.fn();
    const { container } = render(<ProjectCreator mode="create" onSubmit={onSubmit} onCancel={vi.fn()} />);
    fireEvent.change(container.querySelector("#story-project-setup-id")!, { target: { value: "我的小说" } });
    fireEvent.change(container.querySelector("#story-project-setup-name")!, { target: { value: "我的小说" } });
    fireEvent.submit(container.querySelector("form")!);
    expect(onSubmit).not.toHaveBeenCalled();
    expect(container.querySelector("[role='alert']")?.textContent).toBeTruthy();
  });

  it("合法输入提交 { project_id, name, description }（都 trim）", () => {
    const onSubmit = vi.fn();
    const { container } = render(<ProjectCreator mode="create" onSubmit={onSubmit} onCancel={vi.fn()} />);
    fireEvent.change(container.querySelector("#story-project-setup-id")!, { target: { value: " novel " } });
    fireEvent.change(container.querySelector("#story-project-setup-name")!, { target: { value: " 小说 " } });
    fireEvent.submit(container.querySelector("form")!);
    expect(onSubmit).toHaveBeenCalledWith({ project_id: "novel", name: "小说", description: "" });
  });
});
