import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import TemplateModal from "./TemplateModal";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";

const service = vi.hoisted(() => ({
  listTemplates: vi.fn(),
  createNoteFromTemplate: vi.fn(),
  // 「已存在就不发请求」的守卫要读 `['notes', projectId]`（与面板共用同一个 query）。
  listNotes: vi.fn(),
}));
const documents = vi.hoisted(() => ({ read: vi.fn(), create: vi.fn(), save: vi.fn(), remove: vi.fn() }));

vi.mock("@app/services/project-service", () => ({ createProjectService: () => service }));
vi.mock("@app/services/document-service", () => ({ createDocumentService: () => documents }));

/**
 * **真词条，逐字取自 `locales/zh-CN.json`**（`notes.already_exists`，原文含换行）。
 *
 * 为什么用真文案而不是转述：转述只验证「插值发生了」，真文案**同时**把「用户看到的这句话」
 * 钉住——而这两件事的失效方式不同（前者在组件漏传参数时红，后者在词条被改写时红）。
 *
 * 一处已知限制：单测跑在 `frontend/` 里，Vite 的模块解析**不允许**读到仓根的 `locales/`
 * （`import.meta.glob("../../../../locales/*.json")` 返回 0 项、直接 `?raw` 导入报
 * 「Failed to resolve import」），所以这份文案是**手抄同步**的。词条被改名/改占位符时
 * 测试仍然会红（渲染结果跟着词条变、这里的期望不变），但「词条本身没被改动」这件事
 * 只能靠评审看 diff。
 */
const REAL_ALREADY_EXISTS = '此位置已存在名为 "{{name}}" 的文档。\n请选择一个不同的名称。';

const KEYS = [
  "templates.create_from_template", "templates.select_template", "templates.choose_template",
  "templates.available_placeholders", "templates.no_templates", "templates.create_note",
  "templates.create_failed", "notes.prompt_name", "notes.input_placeholder", "common.cancel",
  "notes.empty_name", "sidebar.new_from_template", "validation.forbidden_chars",
  // 已存在守卫的提示（旧版 `notes.already_exists`）。
  "notes.already_exists",
];

function renderModal(props: Partial<React.ComponentProps<typeof TemplateModal>> = {}) {
  const onClose = vi.fn();
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <TemplateModal projectId="p1" targetFolder="" onClose={onClose} {...props} />
    </QueryClientProvider>,
  );
  // 浮层 **portal 到 `document.body`**（评审 C2），因此查询与断言的根是 `document.body`
  // 而不是 RTL 的 `container`（后者是 React 的挂载点，浮层不在里面）。
  return { onClose, container: document.body };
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
    service.listNotes.mockReset().mockResolvedValue({ notes: [], folders: [] });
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

  /**
   * **I2**：旧版 `app.js:7783-7787` 先 `this.notes.find(note => note.path === notePath)`，
   * 命中就提示并返回——**一个请求都不发**。少了这条，`POST /api/templates/create-note`
   * 会打到已存在的路径上（服务端可能覆盖内容），而且那一刻旧版一个请求都没有，
   * oracle 会把它报成 onlyInNext。
   */
  it("目标文档已存在时不发请求，并给出带真实名字的提示", async () => {
    // 哨兵字典里 `notes.already_exists` 是没有占位符的整串哨兵，**测不到「参数插进去了没有」**：
    // 把 `{{name}}` 漏掉也照样「包含哨兵」。因此这一条用 overrides 换成带占位符的真实词条。
    installSentinelDictionary(KEYS, { "notes.already_exists": REAL_ALREADY_EXISTS });
    service.listNotes.mockResolvedValue({
      notes: [{ path: "第一卷/开篇.md", name: "开篇", type: "note" }],
      folders: ["第一卷"],
    });
    const { container } = renderModal({ targetFolder: "第一卷" });
    const select = await readyWithTemplates(container);
    fireEvent.change(select, { target: { value: "章节" } });
    fireEvent.change(nameInput(container), { target: { value: "开篇" } });
    fireEvent.click(createButton());

    await waitFor(() => expect(container.querySelector("[role='alert']")).toBeTruthy());
    // 旧版 `app.js:7779` 传的是 `{ name: validation.sanitized }`——名字必须**真的出现在文案里**。
    // 只断言「有 alert」或「文案是哨兵」都测不到这一点（哨兵值里没有占位符，漏填 `{{name}}`
    // 也照样「包含哨兵」），所以这里断言整条渲染结果。
    expect(container.querySelector("[role='alert']")?.textContent).toBe(
      '此位置已存在名为 "开篇" 的文档。\n请选择一个不同的名称。',
    );
    expect(service.createNoteFromTemplate, "已存在时必须一个请求都不发").not.toHaveBeenCalled();
  });

  it("同样的名字但落在别的目录时照样发请求（守卫按完整路径判定，不是按名字）", async () => {
    service.listNotes.mockResolvedValue({
      notes: [{ path: "别处/开篇.md", name: "开篇", type: "note" }],
      folders: ["别处"],
    });
    const { container } = renderModal({ targetFolder: "第一卷" });
    const select = await readyWithTemplates(container);
    fireEvent.change(select, { target: { value: "章节" } });
    fireEvent.change(nameInput(container), { target: { value: "开篇" } });
    fireEvent.click(createButton());

    await waitFor(() => expect(service.createNoteFromTemplate).toHaveBeenCalled());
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
    // `select.value` 单独看是弱的（不匹配时也读回 ""），配一条行为断言才可分辨：
    // 只填名字就能提交，说明预选出来的 `selectedTemplate` 是**真**的。
    fireEvent.change(nameInput(container), { target: { value: "开篇" } });
    expect(createButton().disabled).toBe(false);
  });

  /**
   * **I3**：这条原来断言 `select.value === ""`——那是**恒真**的：
   * `<select>` 的 value 与任何 option 都不匹配时，读回来本来就是 `""`。
   * 也就是说，一个「把已删除的模板名照样预选上」的实现同样能通过。
   * 换成两个真正可分辨的观察点：创建按钮**仍然禁用**、点它**不发请求**
   * （预选上了一个不在选项里的值会让 `selectedTemplate` 为真、按钮变可用）。
   */
  it("上次用过的模板已不存在时保持未选：按钮仍禁用且提交不发请求", async () => {
    localStorage.setItem("lastUsedTemplate", "已删除的模板");
    const { container } = renderModal();
    await readyWithTemplates(container);
    fireEvent.change(nameInput(container), { target: { value: "开篇" } });

    expect(createButton().disabled, "没有真实选中任何模板，按钮必须仍然禁用").toBe(true);
    fireEvent.click(createButton());
    expect(service.createNoteFromTemplate).not.toHaveBeenCalled();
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
