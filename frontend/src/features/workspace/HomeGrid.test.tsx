import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import HomeGrid from "./HomeGrid";
import { buildFolderTree } from "@app/domain/folder-tree";
import { applyTranslations } from "@app/i18n";
// 主题源文件（Vite 的 `?raw`，与 `globals.test.ts` 同一取法）：用来核验内联样式引用的
// token 名真的存在——见下面那条面包屑用例。
import globalsCss from "@app/design/globals.css?raw";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";

const KEYS = [
  "story.project_required", "story.project_entry_description", "homepage.no_notes_title",
  "homepage.no_notes_desc", "homepage.folder_empty", "homepage.title", "homepage.note_singular",
  "homepage.note_plural", "homepage.folder_singular", "homepage.folder_plural",
  "homepage.showing_notes", "toolbar.delete_note", "toolbar.delete_image", "common.delete",
  "app.tagline", "sidebar.new_button",
  // 任务书的 KEYS 漏了两条本组件真的会渲染的 key。哨兵字典里没有它们时 `t()` 只会回退成
  // 字面 key，于是「文案来自词表」这类断言在这些位置**没有覆盖面**（不是恒真，是不存在）。
  "story.create_open_project", "homepage.get_started",
];
const notes = [{ path: "第一卷/开篇.md", name: "开篇", type: "note", folder: "第一卷" }];
const folders = ["第一卷"];
const tree = buildFolderTree(notes, folders, { sortMode: "a-z", hideUnderscoreFolders: false });

// 空目录用例：同一棵树，但当前目录是一个没有任何内容的目录。
const EMPTY_FOLDER = "空目录";
const treeWithEmpty = buildFolderTree(notes, [...folders, EMPTY_FOLDER], {
  sortMode: "a-z",
  hideUnderscoreFolders: false,
});

// 媒体卡用例：目录里一图一文，用来验「打开按类型分流、删除按类型分流」。
const mediaNotes = [
  { path: "第一卷/开篇.md", name: "开篇", type: "note", folder: "第一卷" },
  { path: "第一卷/封面.png", name: "封面", type: "image", folder: "第一卷" },
];
const mediaTree = buildFolderTree(mediaNotes, folders, {
  sortMode: "a-z",
  hideUnderscoreFolders: false,
});

/** 51 篇笔记（上限 50），用来验「不渲染余下卡片」。 */
const manyNotes = Array.from({ length: 51 }, (_, index) => ({
  path: `第${index + 1}篇.md`,
  name: `第${index + 1}篇`,
  type: "note",
}));
const manyTree = buildFolderTree(manyNotes, [], { sortMode: "a-z", hideUnderscoreFolders: false });

/**
 * 渲染一张已就绪的首页网格。
 *
 * **与任务书样例的两处差异（已写进报告）**：
 * 1. 样例里 `overrides` 被并进了 `handlers`，于是 `renderGrid({ selectedFolder: "第一卷" })`
 *    渲染的**还是根层**（`selectedFolder=""` 是写死的），那一行的 overrides 变成了一个
 *    无人读的 `handlers.selectedFolder`。这里改成：`overrides` 覆盖 **props**，
 *    只有 `handlers` 是「在默认 mock 上合并」。这样「进入目录」才真的能渲染出来。
 * 2. 样例的第三条用例在**根层**点「开篇」这张笔记卡，而这棵树里的笔记在 `第一卷` 下
 *    （`homepageNotes(tree, "")` 只有根笔记，`app.js:795-812`）——根层根本没有这张卡。
 *    该用例已拆成根层（目录卡）与目录内（笔记卡）两段，意图不变。
 */
function renderGrid(overrides: Partial<Parameters<typeof HomeGrid>[0]> = {}) {
  const handlers = {
    onOpenFolder: vi.fn(),
    onOpenItem: vi.fn(),
    onDeleteNote: vi.fn(),
    onDeleteMedia: vi.fn(),
    onDeleteFolder: vi.fn(),
    onNewItem: vi.fn(),
    ...overrides.handlers,
  };
  const view = render(
    <HomeGrid
      projectReady
      tree={tree}
      notes={notes}
      folders={folders}
      selectedFolder=""
      loading={false}
      {...overrides}
      handlers={handlers}
    />,
  );
  return Object.assign(handlers, { container: view.container });
}

describe("HomeGrid", () => {
  beforeEach(() => installSentinelDictionary(KEYS));

  it("未就绪时只显示项目闸门态（不放网格）", () => {
    render(
      <HomeGrid projectReady={false} tree={{}} notes={[]} folders={[]} selectedFolder="" loading={false} handlers={{} as never} />,
    );
    expect(screen.getByText(sentinel("story.project_required"))).toBeTruthy();
    expect(screen.queryByText(sentinel("homepage.no_notes_title"))).toBeNull();
  });

  it("项目为空时显示欢迎态，不显示卡片网格", () => {
    render(
      <HomeGrid projectReady tree={{}} notes={[]} folders={[]} selectedFolder="" loading={false} handlers={{} as never} />,
    );
    expect(screen.getByText(sentinel("homepage.no_notes_desc"))).toBeTruthy();
  });

  it("网格态渲染目录卡与笔记卡；点目录进目录、点笔记打开", () => {
    // 根层：目录卡。
    const atRoot = renderGrid();
    fireEvent.click(screen.getByRole("button", { name: /第一卷/ }));
    expect(atRoot.onOpenFolder).toHaveBeenCalledWith("第一卷");
    // 目录内：笔记卡（这棵树里的笔记在 `第一卷` 下，根层只有目录卡）。
    const inFolder = renderGrid({ selectedFolder: "第一卷" });
    fireEvent.click(screen.getByRole("button", { name: /开篇/ }));
    expect(inFolder.onOpenItem).toHaveBeenCalledWith("第一卷/开篇.md", "note");
  });

  it("目录卡在网格态显示删除按钮，笔记卡的删除按类型分流", () => {
    const handlers = renderGrid();
    fireEvent.click(screen.getByLabelText(sentinel("common.delete")));
    expect(handlers.onDeleteFolder).toHaveBeenCalledWith("第一卷", "第一卷");
    // 笔记在目录里，返回根层才能看到笔记卡
    const inFolder = renderGrid({ selectedFolder: "第一卷" });
    fireEvent.click(screen.getAllByLabelText(sentinel("toolbar.delete_note")).at(-1)!);
    expect(inFolder.onDeleteNote).toHaveBeenCalledWith("第一卷/开篇.md", "开篇");
  });

  /**
   * 统计条：**两段真值**，而且必须与目录卡上的那一份计数可分辨。
   *
   * 这条原来写的是 `getByText(new RegExp(sentinel("homepage.note_singular")))`——它命中的是
   * **目录卡**上的 `1 «homepage.note_singular»`（卡片也按单复数 key 显示自己的笔记数），
   * 于是把 `StatsBar` 整个删掉它照样绿。现在按统计条真正的两段文案断言：
   * 根层是「0 篇笔记」（笔记都在 `第一卷` 里）+「1 个目录」。
   * 卡片上那份是 `1 «homepage.note_singular»`（单数、且没有目录段），两者不可能互相冒充。
   */
  it("统计条用单复数 key 显示当前目录的笔记数与目录数", () => {
    const { container } = renderGrid();
    const text = container.textContent ?? "";
    expect(text, "根层 0 篇笔记（复数）").toContain(`0 ${sentinel("homepage.note_plural")}`);
    expect(text, "根层 1 个目录（单数）").toContain(`1 ${sentinel("homepage.folder_singular")}`);
    // 卡片上那一份是**单数**的笔记计数——它冒充不了上面那两段。
    expect(text, "卡片上的计数是单数笔记").toContain(`1 ${sentinel("homepage.note_singular")}`);
    expect(text).not.toContain(`1 ${sentinel("homepage.note_plural")}`);
  });

  it("统计条的目录段只在有子目录时渲染，笔记数为复数时用复数 key", () => {
    // 第一卷 里有两篇（一图一文）→ 笔记数是复数；该目录没有子目录 → 目录段整段不渲染。
    const { container } = renderGrid({ tree: mediaTree, selectedFolder: "第一卷" });
    const text = container.textContent ?? "";
    expect(text).toContain(`2 ${sentinel("homepage.note_plural")}`);
    expect(text, "没有子目录时不该出现目录计数").not.toContain(sentinel("homepage.folder_singular"));
    expect(text).not.toContain(sentinel("homepage.folder_plural"));
  });
});

/**
 * 上面五条是任务书的样例。下面四条补的是样例**碰不到**的分支，每条都对应一个
 * 「实现写错也照样全绿」的形态：
 *
 * - **目录空态**：样例里所有目录都非空。少了这个状态，进空目录会渲染一个空网格，
 *   而**面包屑是唯一的退路**——它必须同时在这个状态里存在。
 * - **50 张上限**：样例只有 1 篇笔记。不切片时 51 张卡全渲染，页面上多出 1 张。
 * - **媒体卡**：样例里没有任何媒体条目。媒体查看器属计划 6，点击**不得**走打开动作；
 *   删除则必须走 `onDeleteMedia`（走成 `onDeleteNote` 会在旧版删掉一个不存在的笔记路径）。
 * - **删除按钮不冒泡**：少了 `stopPropagation`，点删除会顺带打开/进入那一项。
 */
describe("HomeGrid（样例未覆盖的分支）", () => {
  beforeEach(() => installSentinelDictionary(KEYS));

  it("目录空态：显示 folder_empty，且面包屑仍然在（否则退不回上一层）", () => {
    const handlers = {
      onOpenFolder: vi.fn(),
      onOpenItem: vi.fn(),
      onDeleteNote: vi.fn(),
      onDeleteMedia: vi.fn(),
      onDeleteFolder: vi.fn(),
      onNewItem: vi.fn(),
    };
    render(
      <HomeGrid
        projectReady
        tree={treeWithEmpty}
        notes={notes}
        folders={[...folders, EMPTY_FOLDER]}
        selectedFolder={EMPTY_FOLDER}
        loading={false}
        handlers={handlers}
      />,
    );

    expect(screen.getByText(sentinel("homepage.folder_empty"))).toBeTruthy();
    // 面包屑：根名 + 当前目录两节；点根名回到根。
    fireEvent.click(screen.getByRole("button", { name: sentinel("homepage.title") }));
    expect(handlers.onOpenFolder).toHaveBeenCalledWith("");
    // 空态里不该有卡片，也不该有统计条（旧版的 stats bar 挂在「有内容」之下）。
    expect(screen.queryAllByLabelText(sentinel("common.delete"))).toHaveLength(0);
  });

  it("超过 50 篇只渲染 50 张卡，并显示 showing_notes 的 shown/total", () => {
    // 这一条**必须**换成带占位符的词条：哨兵值 `«homepage.showing_notes»` 里没有
    // `{{shown}}`/`{{total}}`，用它的话「参数到底传没传」在 DOM 上完全看不出来——
    // 不传参数的实现照样绿。这里给一条真的模板，漏传参数就会渲染出字面量 `{{shown}}`。
    applyTranslations({
      locale: { homepage: { showing_notes: "显示 {{shown}} / {{total}} 篇" } },
      fallback: {},
    });

    render(
      <HomeGrid
        projectReady
        tree={manyTree}
        notes={manyNotes}
        folders={[]}
        selectedFolder=""
        loading={false}
        handlers={{ onNewItem: vi.fn() } as never}
      />,
    );

    // 卡片本体是 role=button 且带 aria-label（`^第\d+篇$` 不会命中统计条/面包屑/删除按钮）。
    expect(screen.getAllByRole("button", { name: /^第\d+篇$/ })).toHaveLength(50);
    expect(screen.getByText("显示 50 / 51 篇")).toBeTruthy();
  });

  it("媒体卡：点击只上报类型、删除走 onDeleteMedia（不是 onDeleteNote）", () => {
    const handlers = {
      onOpenFolder: vi.fn(),
      onOpenItem: vi.fn(),
      onDeleteNote: vi.fn(),
      onDeleteMedia: vi.fn(),
      onDeleteFolder: vi.fn(),
      onNewItem: vi.fn(),
    };
    render(
      <HomeGrid
        projectReady
        tree={mediaTree}
        notes={mediaNotes}
        folders={folders}
        selectedFolder="第一卷"
        loading={false}
        handlers={handlers}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "封面" }));
    // 打开动作**原样上报类型**（旧版 `openItem(path, type)`）；媒体查看器属计划 6，
    // 「不发请求」的守卫在 WorkspaceMain 的调用点（见该文件的 onOpenItem 注释）。
    expect(handlers.onOpenItem).toHaveBeenCalledWith("第一卷/封面.png", "image");

    fireEvent.click(screen.getByLabelText(sentinel("toolbar.delete_image")));
    expect(handlers.onDeleteMedia).toHaveBeenCalledWith("第一卷/封面.png");
    expect(handlers.onDeleteNote, "媒体条目不得走笔记的删除分支").not.toHaveBeenCalled();
  });

  it("面包屑：当前节 accent + 600，其它节不是；内联 var() 引用必须是主题里真的存在的 token", () => {
    render(
      <HomeGrid
        projectReady
        tree={tree}
        notes={notes}
        folders={folders}
        selectedFolder="第一卷"
        loading={false}
        handlers={{ onOpenFolder: vi.fn(), onNewItem: vi.fn() } as never}
      />,
    );

    const root = document.querySelector("[data-crumb-path='']") as HTMLElement;
    const current = document.querySelector("[data-crumb-path='第一卷']") as HTMLElement;
    expect(root).toBeTruthy();
    expect(current).toBeTruthy();

    expect(current.style.fontWeight).toBe("600");
    expect(current.getAttribute("aria-current")).toBe("page");
    // 根节在上面的目录里**不是**当前节：两条一起才说明「当前」是被判出来的，
    // 而不是给每一节都套了同一份样式。
    expect(root.style.fontWeight).not.toBe("600");
    expect(root.getAttribute("aria-current")).toBeNull();

    // **这条是浏览器实测踩出来的缺陷的结构判据**：内联样式引用了主题里不存在的自定义属性时
    // （第一版抄了旧版样式表的 `--accent-primary` / `--text-secondary`），整条 `color`
    // 声明在计算值阶段失效，元素**继承**父节点的颜色——加粗照常生效，所以
    // 「加粗了但没变色」在 jsdom 里、在真实浏览器里都**不报错**，只有量计算样式才看得见
    // （实测两节 color 完全相同）。
    // jsdom 不做变量解析，所以这里退一步检验**引用本身**：每个 `var(--x)` 的 `--x`
    // 都必须在主题源文件里定义。名字写错的实现会在这一行红。
    for (const element of [root, current]) {
      for (const match of (element.getAttribute("style") ?? "").matchAll(/var\((--[\w-]+)\)/g)) {
        expect(globalsCss, `内联样式引用了主题里不存在的 token：${match[1]}`).toContain(`${match[1]}:`);
      }
    }
  });

  /**
   * **键盘冒泡（Task 8 评审逐字判定）**：删除按钮是卡片的**后代**，卡片上的 `onKeyDown`
   * 会收到它的键盘事件——在删除按钮上按 Enter/Space 于是执行了**打开目录**（`preventDefault`
   * 还会取消按钮自身的 Enter 激活），删除确认框永远不出现。鼠标路径有 `stopPropagation` 与断言，
   * 键盘路径原先一条断言都没有。
   *
   * jsdom 的一个已知缺口：它**不实现**「`<button>` 上的 Enter 触发 click」这条浏览器行为，
   * 所以「删除回调被调用」这一半只能按浏览器的真实序列验（`keydown` 之后浏览器补一个 `click`）。
   * 只断言 `keydown` 那一半会把一个 jsdom 缺失的行为当成断言对象。
   */
  it("在删除按钮上按 Enter 不会打开目录（冒泡守卫），浏览器的补击仍然删除", () => {
    const handlers = renderGrid();
    const deleteButton = screen.getByLabelText(sentinel("common.delete"));

    fireEvent.keyDown(deleteButton, { key: "Enter" });
    expect(handlers.onOpenFolder, "键盘路径不得执行「进入目录」").not.toHaveBeenCalled();

    // 这里**刻意不断言** `onDeleteFolder` 未被调用：jsdom 不实现「`<button>` 上 Enter 触发
    // click」，那一刻它**不可能**被调用——那种断言今天不可能失败，是零信息量的假覆盖。
    // 删除动作真正走的是浏览器的补击（下面这一行），它的断言才是有信息量的那一条。

    // 浏览器在 Enter 之后补的那一次 click——删除动作走的是它。
    fireEvent.click(deleteButton);
    expect(handlers.onDeleteFolder).toHaveBeenCalledWith("第一卷", "第一卷");
    expect(handlers.onOpenFolder).not.toHaveBeenCalled();
    // **计数断言**：`toHaveBeenCalledWith` 容忍额外调用，因此「keydown 里也删一次」这种
    // **破坏性双删**（真实后果是发两条 `DELETE`）能通过它。这条把「一次键盘激活 + 一次补击
    // 只产生一次删除」钉住——它同时也是上面那条被删掉的零信息断言想表达的东西，
    // 但可判别（删掉守卫、或让 keydown 也触发删除，都会红）。
    expect(handlers.onDeleteFolder, "一次激活只删一次").toHaveBeenCalledTimes(1);
  });

  it("在删除按钮上按 Space 同样不会打开目录", () => {
    const handlers = renderGrid();
    fireEvent.keyDown(screen.getByLabelText(sentinel("common.delete")), { key: " " });
    expect(handlers.onOpenFolder).not.toHaveBeenCalled();
  });

  it("在卡片**本体**上按 Enter 仍然打开（守卫不能把正常键盘激活一起挡掉）", () => {
    const handlers = renderGrid();
    fireEvent.keyDown(screen.getByRole("button", { name: "第一卷" }), { key: "Enter" });
    expect(handlers.onOpenFolder).toHaveBeenCalledWith("第一卷");
  });

  it("点删除按钮不会顺带进入目录/打开笔记（stopPropagation）", () => {
    const handlers = {
      onOpenFolder: vi.fn(),
      onOpenItem: vi.fn(),
      onDeleteNote: vi.fn(),
      onDeleteMedia: vi.fn(),
      onDeleteFolder: vi.fn(),
      onNewItem: vi.fn(),
    };
    render(
      <HomeGrid
        projectReady
        tree={tree}
        notes={notes}
        folders={folders}
        selectedFolder=""
        loading={false}
        handlers={handlers}
      />,
    );

    fireEvent.click(screen.getByLabelText(sentinel("common.delete")));
    expect(handlers.onDeleteFolder).toHaveBeenCalled();
    expect(handlers.onOpenFolder, "删除目录不得顺带进入该目录").not.toHaveBeenCalled();
  });
});
