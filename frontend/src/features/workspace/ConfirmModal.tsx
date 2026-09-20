import { createPortal } from "react-dom";
import { t } from "@app/i18n";
import { useOverlayKeyboard } from "./overlay";

type ConfirmModalProps = {
  /** 空串表示用默认标题（旧版 `title || t('common.confirm_title')`）。 */
  title?: string;
  message: string;
  confirmLabel: string;
  cancelLabel: string;
  danger: boolean;
  onConfirm: () => void;
  onCancel: () => void;
};

/**
 * 确认框（旧版 `index.html:10491-10541`）。取代 `window.confirm`，因此它必须比其它
 * 模态**更高**：`z-index: 1250` 高于下拉的 1000 与命名/模板模态的 1100/1200
 * ——重命名失败后弹出的确认框若被下层模态盖住，用户会以为界面卡死。
 *
 * 逐条对齐：`role="alertdialog"` + `aria-modal="true"` +
 * `aria-labelledby="confirm-modal-title"` + `aria-describedby="confirm-modal-desc"`
 * （三个 id 都必须真的有对应元素，否则读屏只读出「对话框」）；
 * `@click.self` 取消；Escape 取消、Enter 确认（旧版绑在 **window** 上，
 * 这里绑在遮罩上靠事件冒泡覆盖同一批按键）；危险动作用 `--error` 底色。
 */
export default function ConfirmModal({
  title = "",
  message,
  confirmLabel,
  cancelLabel,
  danger,
  onConfirm,
  onCancel,
}: ConfirmModalProps) {
  // 键盘挂 `document`（旧版是 `@keydown.escape.window` / `@keydown.enter.window`）；
  // 浮层 portal 到 `body`（理由见 `overlay.ts`）。Enter 的范围是 **`document`**——与旧版
  // 确认框一致（确认框里没有输入框，Enter 在任何位置都应当确认）。
  useOverlayKeyboard({ onEnter: onConfirm, onEscape: onCancel }, { enterFrom: "document" });

  return createPortal(
    <div
      data-overlay="confirm"
      className="fixed inset-0 flex items-center justify-center p-4"
      style={{ backgroundColor: "rgba(0, 0, 0, 0.5)", zIndex: 1250 }}
      onClick={(event) => {
        if (event.target === event.currentTarget) onCancel();
      }}
    >
      <div
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="confirm-modal-title"
        aria-describedby="confirm-modal-desc"
        className="mx-auto max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-card border border-line bg-surface p-6"
      >
        {/* 标题：旧版 `confirmModalTitle = title || t('common.confirm_title')`
            （`app.js:11348`）。删除项目传的是 `story.delete_project_title`（`app.js:6317`），
            空串时才是默认标题。 */}
        <h2 id="confirm-modal-title" className="mb-3 text-xl font-bold text-ink">
          {title || t("common.confirm_title")}
        </h2>
        <p id="confirm-modal-desc" className="mb-6 whitespace-pre-line text-sm leading-relaxed text-ink-2">
          {message}
        </p>
        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <button
            type="button"
            onClick={onCancel}
            className="w-full rounded-control border border-line bg-inset px-4 py-2.5 font-medium text-ink sm:w-auto"
          >
            {cancelLabel}
          </button>
          <button
            type="button"
            onClick={onConfirm}
            // 底色必须走内联样式：危险/非危险两种底色的切换是这里的**全部**语义，
            // 用类名表达就得写两套类并在测试里读类名（读不到实际生效的那个）。
            // token 名必须是 `globals.css` 里真实存在的 `--red` / `--accent`：引用不存在的
            // 自定义属性时整条声明在计算值阶段失效（既不报错也不回退），按钮会变成透明底。
            style={{ backgroundColor: danger ? "var(--red)" : "var(--accent)" }}
            className="w-full rounded-control px-4 py-2.5 font-medium text-white sm:w-auto"
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
