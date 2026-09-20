import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import TemplateModal from "./TemplateModal";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";

const service = vi.hoisted(() => ({ listTemplates: vi.fn(), createNoteFromTemplate: vi.fn() }));
const documents = vi.hoisted(() => ({ read: vi.fn(), create: vi.fn(), save: vi.fn(), remove: vi.fn() }));

vi.mock("@app/services/project-service", () => ({ createProjectService: () => service }));
vi.mock("@app/services/document-service", () => ({ createDocumentService: () => documents }));

const KEYS = [
  "templates.create_from_template", "templates.select_template", "templates.choose_template",
  "templates.available_placeholders", "templates.no_templates", "templates.create_note",
  "templates.create_failed", "notes.prompt_name", "notes.input_placeholder", "common.cancel",
  "notes.empty_name", "sidebar.new_from_template", "validation.forbidden_chars",
];

function renderModal(props: Partial<React.ComponentProps<typeof TemplateModal>> = {}) {
  const onClose = vi.fn();
  const view = render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <TemplateModal projectId="p1" targetFolder="" onClose={onClose} {...props} />
    </QueryClientProvider>,
  );
  return { onClose, container: view.container };
}

async function ready(container: HTMLElement): Promise<HTMLSelectElement> {
  return (await waitFor(() => {
    const select = container.querySelector("select");
    expect(select).toBeTruthy();
    return select as HTMLSelectElement;
  })) as HTMLSelectElement;
}

/** 等到模板列表到位（`<select>` 里除占位项以外还有选项）。 */
async function readyWithTemplates(container: HTMLElement): Promise<HTMLSelectElement> {
  const select = await ready(container);
  await waitFor(() => expect(select.options.length).toBeGreaterThan(1));
  return select;
}

function nameInput(container: HTMLElement): HTMLInputElement {
  return container.querySelector("#template-note-name-input") as HTMLInputElement;
}

function createButton(): HTMLButtonElement {
  return screen.getByRole("button", { name: sentinel("templates.create_note") }) as HTMLButtonElement;
}

describe("TemplateModal", () => {
  beforeEach(() => {
    localStorage.clear();
    installSentinelDictionary(KEYS);
    service.listTemplates.mockReset().mockResolvedValue({ templates: [{ name: "章节" }, { name: "角色" }] });
    service.createNoteFromTemplate.mockReset().mockResolvedValue({ path: "开篇.md" });
    documents.read.mockReset().mockResolvedValue({ path: "开篇.md", content: "# 开篇" });
  });

  it("下拉首项是 `-- 选择模板 --`，其余项是模板名", async () => {
    const { container } = renderModal();
    const select = await readyWithTemplates(container);
    const options = Array.from(select.querySelectorAll("option")).map((option) => option.textContent);
    // 首项是**可选的空占位**（旧版 `'-- ' + t('templates.choose_template') + ' --'`）。
    expect(options[0]).toBe(`-- ${sentinel("templates.choose_template")} --`);
    expect(options.slice(1)).toEqual(["章节", "角色"]);
  });

  it("占位符 cheat-sheet 逐字列出八个占位符", async () => {
    const { container } = renderModal();
    await ready(container);
    for (const token of ["{{date}}", "{{time}}", "{{datetime}}", "{{year}}", "{{month}}", "{{day}}", "{{title}}", "{{folder}}"]) {
      expect(container.textContent).toContain(token);
    }
  });

  it("没有模板时给出空态文案，且创建按钮禁用", async () => {
    service.listTemplates.mockResolvedValue({ templates: [] });
    const { container } = renderModal();
    await waitFor(() => expect(container.textContent).toContain(sentinel("templates.no_templates")));
    expect(createButton().disabled).toBe(true);
  });

  /**
   * 三重禁用：未选模板 / 名称为空 / 无模板，且禁用时 `opacity: 0.5`。
   * 三条条件必须**各自**能禁用——只断言「一开始是禁用的」的实现，去掉任意一条都会静默放行。
   */
  it("创建按钮的三重禁用条件各自生效，且禁用时 opacity 0.5", async () => {
    const { container } = renderModal();
    const select = await readyWithTemplates(container);
    const input = nameInput(container);

    // 1) 名称为空 + 未选模板
    expect(createButton().disabled).toBe(true);
    expect(createButton().style.opacity).toBe("0.5");
    // 2) 名称有了、模板仍未选 → 仍禁用
    fireEvent.change(input, { target: { value: "开篇" } });
    expect(createButton().disabled).toBe(true);
    // 3) 模板选了 → 可用，opacity 恢复
    fireEvent.change(select, { target: { value: "章节" } });
    expect(createButton().disabled).toBe(false);
    expect(createButton().style.opacity).toBe("");
    // 4) 名称清空 → 又禁用
    fireEvent.change(input, { target: { value: "   " } });
    expect(createButton().disabled).toBe(true);
  });

  it("无模板时即使选了名字也禁用（第三条禁用条件）", async () => {
    service.listTemplates.mockResolvedValue({ templates: [] });
    const { container } = renderModal();
    await waitFor(() => expect(container.textContent).toContain(sentinel("templates.no_templates")));
    fireEvent.change(nameInput(container), { target: { value: "开篇" } });
    expect(createButton().disabled).toBe(true);
  });

  it("提交：按 目标目录 + 名称.md 组装 notePath；写 lastUsedTemplate；打开服务端返回的那一篇", async () => {
    const openDocument = vi.fn();
    service.createNoteFromTemplate.mockResolvedValue({ path: "第一卷/开篇.md" });
    const { container, onClose } = renderModal({ targetFolder: "第一卷", openDocument });
    const select = await readyWithTemplates(container);
    fireEvent.change(select, { target: { value: "章节" } });
    fireEvent.change(nameInput(container), { target: { value: "开篇" } });
    fireEvent.click(createButton());

    await waitFor(() =>
      expect(service.createNoteFromTemplate).toHaveBeenCalledWith("p1", {
        templateName: "章节",
        notePath: "第一卷/开篇.md",
      }),
    );
    await waitFor(() => expect(localStorage.getItem("lastUsedTemplate")).toBe("章节"));
    // 打开的是**服务端返回的** path（服务端可能改写），正文来自紧随其后的那次 GET。
    await waitFor(() => expect(openDocument).toHaveBeenCalledWith("p1", "第一卷/开篇.md", "# 开篇", null));
    expect(onClose).toHaveBeenCalled();
  });

  it("名称非法时不发请求，并把错误显示在 role=alert 里", async () => {
    const { container } = renderModal();
    const select = await readyWithTemplates(container);
    fireEvent.change(select, { target: { value: "章节" } });
    fireEvent.change(nameInput(container), { target: { value: "a:b" } });
    fireEvent.click(createButton());

    await waitFor(() => expect(container.querySelector("[role='alert']")).toBeTruthy());
    expect(container.querySelector("[role='alert']")?.textContent).toBe(sentinel("validation.forbidden_chars"));
    expect(service.createNoteFromTemplate).not.toHaveBeenCalled();
  });

  it("预选上次用过的模板（旧版 openTemplateModal 的 lastUsedTemplate 回落）", async () => {
    localStorage.setItem("lastUsedTemplate", "角色");
    const { container } = renderModal();
    const select = await readyWithTemplates(container);
    await waitFor(() => expect(select.value).toBe("角色"));
  });

  it("上次用过的模板已不存在时保持未选（不能预选一个列表里没有的值）", async () => {
    localStorage.setItem("lastUsedTemplate", "已删除的模板");
    const { container } = renderModal();
    const select = await readyWithTemplates(container);
    await waitFor(() => expect(Array.from(select.options).map((option) => option.textContent)).toContain("章节"));
    expect(select.value).toBe("");
  });

  it("创建失败时把服务端 detail 显示在 role=alert 里（不留无说明的失败）", async () => {
    service.createNoteFromTemplate.mockRejectedValue(
      new Error("从模板创建文档失败"),
    );
    const { container } = renderModal();
    const select = await readyWithTemplates(container);
    fireEvent.change(select, { target: { value: "章节" } });
    fireEvent.change(nameInput(container), { target: { value: "开篇" } });
    fireEvent.click(createButton());

    await waitFor(() =>
      expect(container.querySelector("[role='alert']")?.textContent).toBe("从模板创建文档失败"),
    );
  });
});
