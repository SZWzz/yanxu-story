import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { FORBIDDEN_CHARS_DISPLAY } from "@app/domain/filename-validator";
import { t } from "@app/i18n";
import { useOverlayKeyboard } from "./overlay";

/**
 * 新建/重命名共用的命名模态。
 *
 * 旧版是**两个**独立模态：`#legacy-create-name-modal`（新建笔记/文件夹/章节，
 * `index.html:10406-10459`）与重命名文件夹模态（`index.html:10461-10509`）。两者结构
 * 逐字相同（标题 + 描述 + `<label for>` + 输入框 + 提交/取消），只有文案的来源不同，
 * 因此这里合并成一个组件、由 `kind` 选 key —— 合并的是**结构**，不是语义：
 * 四种 kind 的标题/标签/占位符/描述/提交按钮文案各自取不同的 key（见 `copy`）。
 *
 * 逐条对齐的形态：
 * - 输入框 id 是 `create-name-modal-input`（不是旧版那个带 `legacy-` 前缀的 id：
 *   Global Constraints 明确要求**不复用**旧实现的 `#legacy-*` id 与 `react/` 层的
 *   `data-react-*` 标记）；
 * - `<label for>` 与 `aria-label` 取**同一个** key（BC-0117）；
 * - Escape 取消、Enter 提交；`@click.self` 由外层遮罩的 `onClick` + 冒泡判定实现；
 * - 错误槽 `role="alert"`，`busy` 时提交按钮禁用（旧版没有 busy 态——它是 Alpine 的
 *   同步流程；新版是异步入队，不禁用就能连点两下发出两条 `POST`）。
 */
export type NameModalKind = "note" | "folder" | "chapter" | "rename-folder";

type NameModalProps = {
  kind: NameModalKind;
  /**
   * 上下文，**按 kind 含义不同**（旧版这两个模态本来就是两套字段）：
   * - `note` / `folder` / `chapter`：目标目录路径，空串表示项目根；
   * - `rename-folder`：被重命名的目录**路径**（提交时要拿它当 `oldPath`）。
   */
  targetFolder: string;
  /**
   * 只给 `rename-folder` 用：描述文案里的**展示名**（旧版 `renameFolderOldName`）。
   * 不给时回落到 `targetFolder`——把路径当名字显示只在路径是单段时正确，
   * 因此面板一定会显式传它（`onRequestRenameFolder(path, name)` 两个值都有）。
   */
  name?: string;
  value: string;
  /** i18n **key**（来自 `validationErrorMessageKey`），空串表示没有错误。 */
  error: string;
  /**
   * 错误文案的参数。**必须由调用方给**：`validation.forbidden_chars` 的 `{{chars}}` 是静态的
   * （组件自己补），但 `notes.already_exists` / `folders.already_exists` 的 `{{name}}`
   * 只有调用方知道（旧版 `app.js:11202` 传完整笔记路径、`:11223` 传目录名、
   * `:7779` 传校验后的名字）。不给就会在界面上渲染出字面量 `{{name}}`。
   */
  errorParams?: Record<string, string | number>;
  busy: boolean;
  onSubmit: () => void;
  onChange: (value: string) => void;
  onCancel: () => void;
};

function copy(kind: NameModalKind, targetFolder: string, name: string | undefined) {
  const displayName = name ?? targetFolder;
  switch (kind) {
    case "chapter":
      return {
        title: t("story.new_chapter"),
        label: t("story.chapter_title"),
        placeholder: t("story.chapter_title"),
        // 旧版 `createNameModalHelpText`（app.js:11149-11151）：空目录时回落项目根 id。
        help: t("story.new_chapter_help", { folder: targetFolder }),
        submit: t("common.create"),
      };
    case "rename-folder":
      return {
        title: t("folders.rename_modal_title"),
        label: t("folders.rename_modal_label"),
        placeholder: displayName,
        help: t("folders.rename_modal_description", { name: displayName }),
        submit: t("common.rename"),
      };
    case "folder":
      return {
        title: t("sidebar.new_folder"),
        label: t("folders.prompt_name"),
        placeholder: t("folders.input_placeholder"),
        help: targetFolder
          ? t("folders.prompt_name_in_folder", { folder: targetFolder })
          : t("folders.prompt_name_with_path"),
        submit: t("common.create"),
      };
    default:
      return {
        title: t("sidebar.new_note"),
        label: t("notes.prompt_name"),
        placeholder: t("notes.input_placeholder"),
        help: targetFolder
          ? t("notes.prompt_name_in_folder", { folder: targetFolder })
          : t("notes.prompt_name_with_path"),
        submit: t("common.create"),
      };
  }
}

export default function NameModal({
  kind,
  targetFolder,
  name,
  value,
  error,
  errorParams,
  busy,
  onSubmit,
  onChange,
  onCancel,
}: NameModalProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const text = copy(kind, targetFolder, name);

  // 旧版在 `$nextTick` 里 focus + select（`app.js:11120-11126`）：命名模态的默认动作是
  // 直接输入并回车，不聚焦就得多点一下。
  useEffect(() => {
    inputRef.current?.focus();
    inputRef.current?.select();
  }, []);

  const submit = () => {
    if (busy) return;
    onSubmit();
  };

  // 键盘挂 `document`（旧版是 `@keydown.escape.window`），浮层 portal 到 `body`——理由见 `overlay.ts`。
  // Enter 的范围是 **`input`**：旧版把提交绑在名称输入框上（`@keydown.enter`），不是 window。
  useOverlayKeyboard({ onEnter: submit, onEscape: onCancel }, { enterFrom: "input" });

  return createPortal(
    <div
      data-overlay="name"
      // 遮罩层级与旧版一致：1100（低于确认框的 1250，高于下拉的 1000）。
      className="fixed inset-0 z-[1100] flex items-center justify-center"
      style={{ backgroundColor: "rgba(0, 0, 0, 0.5)" }}
      // `@click.self`：点遮罩本体才取消，点面板内部不取消。
      onClick={(event) => {
        if (event.target === event.currentTarget) onCancel();
      }}
    >
      <div className="mx-4 w-full max-w-md rounded-card border border-line bg-surface p-6">
        <h2 className="mb-4 text-xl font-bold text-ink">{text.title}</h2>
        {text.help.trim() ? (
          <p className="mb-4 whitespace-pre-line text-sm leading-6 text-ink-2">{text.help}</p>
        ) : null}

        <div className="mb-4">
          <label
            htmlFor="create-name-modal-input"
            className="mb-2 block text-sm font-medium text-ink-2"
          >
            {text.label}
          </label>
          <input
            id="create-name-modal-input"
            ref={inputRef}
            type="text"
            value={value}
            onChange={(event) => onChange(event.target.value)}
            placeholder={text.placeholder}
            aria-label={text.label}
            autoComplete="off"
            className="w-full rounded-control border border-line bg-inset px-3 py-2 text-sm text-ink"
          />
        </div>

        {error ? (
          <div role="alert" className="mb-4 rounded-control border border-red px-3 py-2 text-sm text-red">
            {/* 禁用字符表由 domain 提供（`app.js:128` 的逐字搬运），不在这里再写一份字面量；
                其余占位符（`{{name}}`）由调用方通过 `errorParams` 给。 */}
            {t(error, { chars: FORBIDDEN_CHARS_DISPLAY, ...errorParams })}
          </div>
        ) : null}

        <div className="flex gap-2">
          <button
            type="button"
            onClick={submit}
            disabled={busy}
            className="flex-1 rounded-control bg-accent px-4 py-2 font-medium text-white disabled:opacity-50"
          >
            {text.submit}
          </button>
          <button
            type="button"
            onClick={onCancel}
            className="flex-1 rounded-control border border-line bg-inset px-4 py-2 font-medium text-ink"
          >
            {t("common.cancel")}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
