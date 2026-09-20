import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Page } from "@app/design/icons";
import { filterQuickSwitcher, type QuickSwitcherNote } from "@app/domain/quick-switcher";
import { t } from "@app/i18n";
import { cn } from "@app/utils/cn";
import { useOverlayKeyboard } from "./overlay";

/**
 * Quick Switcher（旧版 `index.html:10542-10608` + `app.js:14433-14497`）。
 *
 * 三条搬运纪律：
 *
 * 1. **浮层 portal 到 `document.body`**（理由见 `overlay.ts` 的评审 C2：侧栏的
 *    `translate` / `overflow-hidden` / `md:invisible` 会让一个渲染在侧栏里的 `fixed`
 *    浮层量错尺寸、被裁掉、甚至看不见也点不动。jsdom 不做布局，这条只能靠结构守住）。
 * 2. **Enter/↑/↓ 的语义归输入框**：旧版把整组键绑在 `#quickSwitcherInput` 上
 *    （`index.html:10560` 的 `@keydown`），因此 `useOverlayKeyboard` 走 `input` 范围
 *    ——Enter 只在焦点位于输入框（或文本域）里时生效；Escape 仍是浮层级的
 *    （旧版 `@keydown.escape.window`），焦点在哪儿都关。
 * 3. **本组件不取数**：结果列表由调用方（`AppShell`）传入，它复用的是文件树那一条
 *    `['notes', projectId]` 查询。浮层自己再开一个 `useQuery` 会让打开动作多一条
 *    `GET /api/notes`——旧版没有这条请求。
 *
 * 视觉上的 token 映射（旧版用的是旧样式表的名字，本仓主题里不存在那些变量）：
 * `--bg-primary` → `--surface`（卡片底）、`--bg-secondary` → `--inset`（输入框/页脚底）、
 * `--text-primary` → `--ink`、`--text-secondary` → `--ink-2`、`--border-primary` → `--line`、
 * 选中行的 `--bg-tertiary` → `--accent-tint`。引用不存在的自定义属性时整条声明会
 * **静默失效**（不报错、不回退），单测因此直接检查引用名是否在 `globals.css` 里有定义。
 */
type QuickSwitcherProps = {
  /**
   * 候选条目（`/api/notes` 的 `notes` 原样传入）。媒体条目混进来也无妨——
   * `filterQuickSwitcher` 只放行 `type === 'note'`（旧版同一口径）。
   */
  notes: QuickSwitcherNote[];
  /** 打开选中的那条（旧版 `selectQuickSwitcherNote` 的 `loadNote(path)`）。 */
  onSelect: (path: string) => void;
  /** 关闭浮层（旧版 `closeQuickSwitcher()`）。 */
  onClose: () => void;
};

export default function QuickSwitcher({ notes, onSelect, onClose }: QuickSwitcherProps) {
  const [query, setQuery] = useState("");
  const [selectedIndex, setSelectedIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);

  const results = useMemo(() => filterQuickSwitcher(notes, query), [notes, query]);

  /**
   * 旧版 `x-effect`（`index.html:10545`）：浮层打开期间，`query` 或 `notes` 一变就把选中项
   * 归 0。少了这条，「选中第 3 条 → 换个查询只剩 1 条」会留下一个**没有任何行**被选中的
   * 状态（Enter 于是什么都不打开）。
   */
  useEffect(() => {
    setSelectedIndex(0);
  }, [query, notes]);

  // 旧版 `openQuickSwitcher` 的 `$nextTick(() => input.focus())`。
  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  const choose = (note: QuickSwitcherNote | undefined) => {
    if (!note) return;
    // 旧版 `selectQuickSwitcherNote` / 输入框 Enter 分支都是这两步：先打开、再关闭。
    onSelect(note.path);
    onClose();
  };

  /** 旧版 `scrollQuickSwitcherIntoView`（`$nextTick` 之后按索引滚）。 */
  const scrollRowIntoView = (index: number) => {
    const row = listRef.current?.querySelectorAll("[data-quick-switcher-item]")[index] as
      | HTMLElement
      | undefined;
    // jsdom **不实现** `scrollIntoView`（直接调用会抛 TypeError），因此先探测再调用。
    if (row && typeof row.scrollIntoView === "function") row.scrollIntoView({ block: "nearest" });
  };

  // Enter / Escape 走浮层的键盘层：Enter 的范围是 `input`（旧版绑在输入框上），
  // 而 ↑/↓ 必须留在输入框自己的 `onKeyDown` 上——两处都处理 Enter 会让一次回车
  // **打开两次**（两条 `GET /api/notes/<path>`）。
  //
  // `enterFrom: "input"` 只判 `target.tagName`，对**叠在上面的另一层浮层**不够用
  // （评审 I2）：切换器开着时 `Ctrl/Cmd+Alt+N` 会在它上面打开命名模态，两层都挂
  // document 级监听、两层的 `target` 都是 INPUT，于是在**命名模态的输入框**里按回车会
  // 顺带打开切换器里选中的那条（一条旧版不存在的 `GET /api/notes/<path>`）并把切换器关掉。
  // 旧版把整组键绑在 `#quickSwitcherInput` 自己的 `@keydown` 上（`index.html:10560`），
  // 那个事件永远到不了别处的输入框，所以只该有一个效果。因此这里再收一道：
  // **焦点必须在本浮层自己的输入框里**。
  useOverlayKeyboard(
    {
      onEnter: () => {
        if (document.activeElement !== inputRef.current) return;
        choose(results[selectedIndex]);
      },
      onEscape: onClose,
    },
    { enterFrom: "input" },
  );

  const onInputKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    // 旧版 `handleQuickSwitcherKeydown` 的两个夹取：`Math.min(i + 1, len - 1)` /
    // `Math.max(i - 1, 0)`。列表为空时前者得到 -1，与旧版一致（`results[-1]` 是 undefined，
    // Enter 于是什么都不做）。
    if (event.key === "ArrowDown") {
      event.preventDefault();
      const next = Math.min(selectedIndex + 1, results.length - 1);
      setSelectedIndex(next);
      scrollRowIntoView(next);
      return;
    }
    if (event.key === "ArrowUp") {
      event.preventDefault();
      const previous = Math.max(selectedIndex - 1, 0);
      setSelectedIndex(previous);
      scrollRowIntoView(previous);
    }
  };

  const trimmedQuery = query.trim();

  return createPortal(
    <div
      data-overlay="quick-switcher"
      // 顶部对齐（`items-start pt-24`）——与居中的模态不同；层级 1200 与旧版
      // (`index.html:10549` 的 `z-index: 1200`) 一致：低于确认框的 1250，高于命名/模板框的 1100。
      // z-index 走内联而不是类名：它压过一切非 `!important` 的类，且能被测试直接读到数值。
      className="fixed inset-0 flex items-start justify-center pt-24"
      style={{ backgroundColor: "rgba(0, 0, 0, 0.5)", zIndex: 1200 }}
      // `@click.self`：点遮罩本体才关闭，点卡片内部不关闭。
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        className="mx-4 w-full max-w-lg overflow-hidden rounded-card border border-line bg-surface shadow-2xl"
        // 旧版卡片上的 `@click.stop`：与上面的 `.self` 判定叠加，两道都留。
        onClick={(event) => event.stopPropagation()}
      >
        <div className="border-b border-line p-3">
          <input
            id="quickSwitcherInput"
            ref={inputRef}
            type="text"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={onInputKeyDown}
            placeholder={t("quick_switcher.placeholder")}
            // 可访问名与 placeholder 同源（旧版只有 placeholder，没有 aria-label；
            // 输入框需要可读的名字，取同一个 key 是最小偏离）。
            aria-label={t("quick_switcher.placeholder")}
            autoComplete="off"
            className="w-full rounded-control border border-line bg-inset px-3 py-2 text-base text-ink outline-none"
          />
        </div>

        <div id="quickSwitcherResults" ref={listRef} className="max-h-80 overflow-y-auto">
          {results.length === 0 && (
            <div className="p-4 text-center text-sm text-ink-2">
              {t("quick_switcher.no_results")}
            </div>
          )}

          {results.map((note, index) => (
            <div
              key={note.path}
              data-quick-switcher-item
              // `:title=path`：整条路径是悬浮提示，行内只显示名称与目录。
              title={note.path}
              className={cn(
                "flex cursor-pointer items-center gap-3 px-4 py-3 transition-colors",
                index === selectedIndex && "quick-switcher-selected",
              )}
              style={index === selectedIndex ? { backgroundColor: "var(--accent-tint)" } : undefined}
              onClick={() => choose(note)}
              // 旧版 `@mouseenter="quickSwitcherIndex = index"`：悬停即改选中项。
              onMouseEnter={() => setSelectedIndex(index)}
            >
              <Page aria-hidden="true" className="h-4 w-4 flex-shrink-0 text-ink-2" />
              <div className="min-w-0 flex-1">
                <div className="truncate font-medium text-ink">{note.name}</div>
                {/* 旧版 `x-show="note.folder"`：没有目录的条目**不渲染**这一行。 */}
                {note.folder ? <div className="truncate text-xs text-ink-2">{note.folder}</div> : null}
              </div>
            </div>
          ))}

          {/* 旧版：只在**没输入查询**且**有结果**时给「最近」提示。文案见
              `domain/quick-switcher.ts` 的已知偏离说明——它是列表前 10 条，不是按时间排序的最近。 */}
          {!trimmedQuery && results.length > 0 && (
            <div className="px-4 py-2 text-center text-xs italic text-ink-2">
              {t("quick_switcher.recent_hint")}
            </div>
          )}
        </div>

        {/* 键盘提示：`↑↓` / `↵` / `esc` 是**文字**，不是图标（换成图标会改变可见文本）。 */}
        <div className="flex gap-4 border-t border-line bg-inset px-4 py-2 text-xs text-ink-2">
          <span>{`↑↓ ${t("quick_switcher.navigate")}`}</span>
          <span>{`↵ ${t("quick_switcher.open")}`}</span>
          <span>{`esc ${t("quick_switcher.close")}`}</span>
        </div>
      </div>
    </div>,
    document.body,
  );
}
