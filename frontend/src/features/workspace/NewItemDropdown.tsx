import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { EditPencil, Folder, FolderPlus, MultiplePages, Page, PagePlus } from "@app/design/icons";
import { t } from "@app/i18n";

/**
 * 上翻估算常量。**与旧版同值**（`app.js:11016` 的 `const dropdownHeight = 330`），
 * 它在 `test_story_ui.py:105` 被断言过，因此不能凭手感改。
 *
 * jsdom 不做布局，`getBoundingClientRect()` 全是 0，所以常量本身通过
 * `data-dropdown-estimated-height` 属性带到 DOM 上（浏览器侧的观察点），
 * 而它的**用法**由 `newDropdownPosition` 的纯函数单测钉住。
 */
export const DROP_DOWN_ESTIMATED_HEIGHT = 330;
const DROP_DOWN_ESTIMATED_WIDTH = 200;

export type NewItemAction = "chapter" | "project" | "drawing" | "note" | "folder" | "template";

type Rect = { top: number; bottom: number; left: number; right: number };

/**
 * 下拉落点（旧版 `_openNewDropdownChooser`，`app.js:11007-11026`）。
 *
 * 锚点默认在下方 4px、左对齐；右边放不下就按右边缘对齐，下方放不下就翻到上方。
 * 提成纯函数是为了让它可测：jsdom 里 `getBoundingClientRect()` 恒为 0，
 * 一个写在组件里的三元表达式在单测里**永远走不到**任何一条分支。
 */
export function newDropdownPosition(anchor: Rect, viewport: { innerWidth: number; innerHeight: number }) {
  let top = anchor.bottom + 4;
  let left = anchor.left;
  if (left + DROP_DOWN_ESTIMATED_WIDTH > viewport.innerWidth) {
    left = anchor.right - DROP_DOWN_ESTIMATED_WIDTH;
  }
  if (top + DROP_DOWN_ESTIMATED_HEIGHT > viewport.innerHeight) {
    top = anchor.top - DROP_DOWN_ESTIMATED_HEIGHT - 4;
  }
  return { top, left };
}

type NewItemDropdownProps = {
  position: { top: number; left: number };
  /** 只上报用户点了哪一项，**不自己决定落点**（落点由面板结合上下文算，见 FilePanel）。 */
  onAction: (action: NewItemAction) => void;
  onClose: () => void;
};

const STORY_ACTIONS: Array<{ action: NewItemAction; key: string; Icon: typeof Page }> = [
  { action: "chapter", key: "story.new_chapter", Icon: Page },
  { action: "project", key: "story.new_project", Icon: MultiplePages },
  { action: "drawing", key: "sidebar.new_drawing", Icon: EditPencil },
];

const DOCUMENT_ACTIONS: Array<{ action: NewItemAction; key: string; Icon: typeof Page }> = [
  { action: "note", key: "sidebar.new_note", Icon: PagePlus },
  { action: "folder", key: "sidebar.new_folder", Icon: FolderPlus },
  { action: "template", key: "sidebar.new_from_template", Icon: Folder },
];

/**
 * 新建下拉（旧版 `index.html:10228-10318`）。
 *
 * 逐条对齐的形态：
 * - `role="menu"` + `aria-label={t("sidebar.new_button")}`；
 * - 故事段 `#story-new-story-actions`（三项）+ 文档段（三项），六项都是 `role="menuitem"`；
 * - **可访问名一律由可见文字承担**：旧版那六个 emoji 按图标策略必须换成
 *   `@app/design/icons` 的图标，而图标一旦漏出可访问名，`getByRole("menuitem", { name })`
 *   就会命中不到——所以六个图标全部 `aria-hidden`；
 * - `position: fixed` + `z-index: 1000`（低于命名/模板模态的 1100 与确认框的 1250，
 *   否则「从下拉里打开模态」时下拉会盖在模态上面）；
 * - 点击外部关闭（旧版 `@click.outside`）。
 */
export default function NewItemDropdown({ position, onAction, onClose }: NewItemDropdownProps) {
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onPointerDown = (event: PointerEvent) => {
      if (menuRef.current?.contains(event.target as Node)) return;
      onClose();
    };
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, [onClose]);

  const renderItem = ({ action, key, Icon }: { action: NewItemAction; key: string; Icon: typeof Page }) => (
    <button
      key={action}
      type="button"
      role="menuitem"
      onClick={() => onAction(action)}
      className="flex w-full items-center gap-3 px-4 py-2.5 text-left text-sm text-ink hover:bg-hover"
    >
      <Icon aria-hidden="true" className="h-4 w-4 shrink-0 text-ink-2" />
      <span>{t(key)}</span>
    </button>
  );

  // portal 到 `body`：`position: fixed` 会被侧栏的 `translate` 属性改成相对侧栏定位（见 `overlay.ts`）。
  return createPortal(
    <div
      ref={menuRef}
      data-overlay="dropdown"
      // 内联样式承载定位（非 `!important` 的类会被内联样式压过，这是本项目已踩过的坑）。
      style={{ position: "fixed", top: position.top, left: position.left, zIndex: 1000 }}
      data-dropdown-estimated-height={DROP_DOWN_ESTIMATED_HEIGHT}
      className="min-w-[200px] rounded-card border border-line bg-surface py-1 shadow-lg"
    >
      <div role="menu" aria-label={t("sidebar.new_button")}>
        <div id="story-new-story-actions" className="mb-1 border-b border-line px-2 pb-2">
          <div className="px-2 pb-2 pt-1 text-[10px] font-semibold uppercase tracking-wide text-ink-3">
            {t("story.new_story_items")}
          </div>
          {STORY_ACTIONS.map(renderItem)}
        </div>
        <div className="px-4 pb-1 pt-1 text-[10px] font-semibold uppercase tracking-wide text-ink-3">
          {t("story.new_document_items")}
        </div>
        {DOCUMENT_ACTIONS.map(renderItem)}
      </div>
    </div>,
    document.body,
  );
}
