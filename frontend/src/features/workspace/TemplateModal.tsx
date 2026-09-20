import { useState } from "react";
import { createPortal } from "react-dom";
import { useQuery } from "@tanstack/react-query";
import { projectKeys } from "@app/state/query-keys";
import { t } from "@app/i18n";
import { validateFilename, validationErrorMessageKey } from "@app/domain/filename-validator";
import { projectService, useNotesQuery } from "./hooks";
import { serverMessage } from "./errors";
import { useCreateNoteFromTemplate, type OpenDocument } from "./mutations";
import { useOverlayKeyboard } from "./overlay";

/** 旧版 `index.html:10355-10362` 逐字列出的八个占位符，顺序也一致。 */
const PLACEHOLDERS = ["date", "time", "datetime", "year", "month", "day", "title", "folder"];

type TemplateModalProps = {
  projectId: string;
  /** 新建落点目录（空串 = 项目根），由面板按 `inferredNewItemTargetFolder` 算好传进来。 */
  targetFolder: string;
  openDocument?: OpenDocument;
  onClose: () => void;
};

/**
 * 从模板新建文档（旧版 `index.html:10319-10404` + `app.js:7749-7823`）。
 *
 * 模板列表**只在模态打开时才取**（组件按 `templateModalOpen` 挂载/卸载），
 * 而不是随项目一起取。理由不是省流量，而是 oracle 的请求序列：项目切换时旧版会打
 * `GET /api/templates`，新版在本切片**不该**跟着打（那条在 `oracle-workspace.spec.mjs`
 * 的未迁移清单里，命中 0 次会让用例失败）；等到「打开模态」这个动作发生时再取，
 * 两侧的请求序列仍然一致。
 *
 * 三重禁用的创建按钮（旧版 `:disabled="!selectedTemplate || !newTemplateNoteName.trim()
 * || availableTemplates.length === 0"`）：未选模板 / 名称为空 / 一个模板都没有。
 * 禁用时给 `opacity: 0.5`——**内联样式**，因为它与启用态只差这一处视觉。
 */
export default function TemplateModal({
  projectId,
  targetFolder,
  openDocument,
  onClose,
}: TemplateModalProps) {
  const templatesQuery = useQuery({
    queryKey: projectKeys.templates(projectId),
    queryFn: () => projectService.listTemplates(projectId),
    enabled: Boolean(projectId),
  });
  const templates = templatesQuery.data?.templates ?? [];
  // 复用面板已经在用的同一个 query（`['notes', projectId]`），**不会多打请求**；只用来做
  // 旧版那条「已存在就不发请求」的守卫（`app.js:7783-7787`）。
  const notes = useNotesQuery(projectId).data?.notes ?? [];

  // 上次用过的模板：`lastUsedTemplate` 是 Global Constraints 逐字保留的键。
  // **只有它仍在列表里**才预选（旧版 `app.js:11032-11034`）：预选一个已删除的模板名，
  // 提交时服务端会报错，而用户看不出哪里不对。
  const [selectedTemplate, setSelectedTemplate] = useState("");
  const [name, setName] = useState("");
  // 错误是「key + 参数」：`notes.already_exists` 的 `{{name}}` 只有这里知道
  // （旧版 `app.js:7779` 传 `validation.sanitized`）。只存 key 会渲染出字面量 `{{name}}`。
  const [localError, setLocalError] = useState<{ key: string; params?: Record<string, string | number> } | null>(null);
  const [prefilled, setPrefilled] = useState(false);

  if (!prefilled && templates.length > 0) {
    // 列表到位后的**一次**预选；之后用户的显式选择不再被覆盖（旧版是打开时算一次）。
    setPrefilled(true);
    const lastUsed = localStorage.getItem("lastUsedTemplate") ?? "";
    if (lastUsed && templates.some((template) => template.name === lastUsed)) {
      setSelectedTemplate(lastUsed);
    }
  }

  const create = useCreateNoteFromTemplate(projectId, openDocument);

  const trimmed = name.trim();
  const disabled = !selectedTemplate || !trimmed || templates.length === 0;

  const submit = () => {
    if (disabled) return;
    const validation = validateFilename(trimmed);
    if (!validation.valid) {
      // 本地拒绝：**不发请求**（旧版 `app.js:7757-7761` 同样先校验再建）。
      setLocalError({ key: validationErrorMessageKey(validation, "note") });
      return;
    }
    const fileName = validation.sanitized.toLowerCase().endsWith(".md")
      ? validation.sanitized
      : `${validation.sanitized}.md`;
    const notePath = targetFolder ? `${targetFolder}/${fileName}` : fileName;
    // 旧版 `app.js:7783-7787`：先 `this.notes.find(note => note.path === notePath)`，
    // 命中就提示并返回——**一个请求都不发**。少了这条，`POST /api/templates/create-note`
    // 会打到一个已存在的路径上（服务端可能覆盖内容），而且是 oracle 能抓到的
    // onlyInNext（旧版那一刻一个请求都没有）。
    if (notes.some((note) => note.path === notePath)) {
      setLocalError({ key: "notes.already_exists", params: { name: validation.sanitized } });
      return;
    }
    setLocalError(null);
    create.mutate(
      { templateName: selectedTemplate, notePath },
      { onSuccess: () => onClose() },
    );
  };

  // 失败文案：本地校验错误优先，否则取这次 mutation 的错误。
  // `panelError` 也会被 mutation 写上（面板那一行的「每个失败都有文本」），
  // 这里再显示一次是因为模态盖着面板——只写 panelError 的话，用户盯着一个不动的模态
  // 什么也看不到（设计 §8.5 的「无文本说明的 error 状态」）。
  const errorKey = localError?.key ?? "";
  const errorParams = localError?.params;
  const errorMessage = create.error ? serverMessage(create.error) : "";

  // 键盘挂 `document`（旧版是 `@keydown.enter` 在输入框、`@keydown.escape.window`），
  // 浮层 portal 到 `body`——理由见 `overlay.ts`。Enter 的范围与旧版一致：**只在输入框里**。
  useOverlayKeyboard({ onEnter: submit, onEscape: onClose }, { enterFrom: "input" });

  return createPortal(
    <div
      data-overlay="template"
      className="fixed inset-0 z-[1100] flex items-center justify-center"
      style={{ backgroundColor: "rgba(0, 0, 0, 0.5)" }}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="mx-4 w-full max-w-md rounded-card border border-line bg-surface p-6">
        <h2 className="mb-4 text-xl font-bold text-ink">{t("templates.create_from_template")}</h2>

        <div className="mb-4">
          <label htmlFor="template-select" className="mb-2 block text-sm font-medium text-ink-2">
            {t("templates.select_template")}
          </label>
          <select
            id="template-select"
            aria-label={t("templates.select_template")}
            value={selectedTemplate}
            onChange={(event) => setSelectedTemplate(event.target.value)}
            className="w-full rounded-control border border-line bg-inset px-3 py-2 text-sm text-ink"
          >
            <option value="">{`-- ${t("templates.choose_template")} --`}</option>
            {templates.map((template) => (
              <option key={template.name} value={template.name}>
                {template.name}
              </option>
            ))}
          </select>
        </div>

        <div className="mb-4">
          <label htmlFor="template-note-name-input" className="mb-2 block text-sm font-medium text-ink-2">
            {t("notes.prompt_name")}
          </label>
          <input
            id="template-note-name-input"
            type="text"
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder={t("notes.input_placeholder")}
            aria-label={t("notes.prompt_name")}
            autoComplete="off"
            className="w-full rounded-control border border-line bg-inset px-3 py-2 text-sm text-ink"
          />
        </div>

        <div className="mb-4 rounded-control bg-inset p-3 text-xs leading-5 text-ink-2">
          <strong>{`${t("templates.available_placeholders")}:`}</strong>
          <br />
          {PLACEHOLDERS.map((token) => (
            <span key={token}>
              <code className="font-mono">{`{{${token}}}`}</code>
              {token === PLACEHOLDERS[PLACEHOLDERS.length - 1] ? null : ", "}
            </span>
          ))}
        </div>

        {templates.length === 0 && (
          <div className="mb-4 rounded-control bg-inset p-3 text-sm text-ink-2">
            {t("templates.no_templates")}
          </div>
        )}

        {errorKey || errorMessage ? (
          <div role="alert" className="mb-4 rounded-control border border-red px-3 py-2 text-sm text-red">
            {errorKey ? t(errorKey, errorParams) : errorMessage}
          </div>
        ) : null}

        <div className="flex gap-2">
          <button
            type="button"
            onClick={submit}
            disabled={disabled}
            // 内联样式承载禁用态：`opacity` 与启用态只差这一处，用类名表达就得同时改两处。
            style={disabled ? { opacity: 0.5, cursor: "not-allowed" } : undefined}
            className="flex-1 rounded-control bg-accent px-4 py-2 font-medium text-white"
          >
            {t("templates.create_note")}
          </button>
          <button
            type="button"
            onClick={onClose}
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
