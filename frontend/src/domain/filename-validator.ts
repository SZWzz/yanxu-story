/**
 * 文件名/路径校验。逐字搬运 `app.js:119-202` 的 `FilenameValidator`，并把
 * `getValidationErrorMessage`（`app.js:7352-7373`）一并搬成 `validationErrorMessageKey`。
 *
 * **为什么它在本切片的搬运清单里**：设计 §4.1 的表**没有列出它**，但创建/重命名路径的
 * 全部语义（禁用字符、Windows 保留名、结尾点/空格）都来自它，且这些语义是用户可见的
 * （错误文案直接显示在命名模态的错误槽里）。因此这是一条对设计搬运清单的**补充**，
 * 需要评审确认，不是「顺手加了点功能」。
 *
 * 搬运纪律：**只搬运不重构**。判定顺序（禁用字符 → 保留名 → 单点 → 结尾点/空格）是
 * 旧版可观察的语义（`a:b.` 报 `forbidden_chars` 而不是 `trailing_dot_space`），
 * 顺序一变错误文案就跟着变。
 */

export type ValidationError =
  | "empty"
  | "forbidden_chars"
  | "reserved_name"
  | "invalid_dot"
  | "trailing_dot_space";

export type ValidationResult =
  | { valid: true; sanitized: string }
  | { valid: false; error: ValidationError; forbiddenChars?: string };

/** 跨 Windows/macOS/Linux 的禁用字符集，含控制字符（`app.js:125`）。 */
const FORBIDDEN_CHARS = /[\\/:*?"<>|\x00-\x1f]/;
const RESERVED_NAMES = /^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)/i;

/** 展示用的可读字符表（`app.js:128`）——`validation.forbidden_chars` 的 `{{chars}}` 取它。 */
export const FORBIDDEN_CHARS_DISPLAY = '\\ / : * ? " < > |';

export function validateFilename(name: string): ValidationResult {
  if (!name || typeof name !== "string") return { valid: false, error: "empty" };
  const trimmed = name.trim();
  if (!trimmed) return { valid: false, error: "empty" };
  if (FORBIDDEN_CHARS.test(trimmed)) {
    return { valid: false, error: "forbidden_chars", forbiddenChars: FORBIDDEN_CHARS_DISPLAY };
  }
  if (RESERVED_NAMES.test(trimmed)) return { valid: false, error: "reserved_name" };
  if (trimmed.startsWith(".") && trimmed.length === 1) return { valid: false, error: "invalid_dot" };
  if (trimmed.endsWith(".") || trimmed.endsWith(" ")) return { valid: false, error: "trailing_dot_space" };
  return { valid: true, sanitized: trimmed };
}

export function validatePath(path: string): ValidationResult {
  if (!path || typeof path !== "string") return { valid: false, error: "empty" };
  const trimmed = path.trim();
  if (!trimmed) return { valid: false, error: "empty" };
  const segments = trimmed.split("/").filter((segment) => segment.length > 0);
  if (segments.length === 0) return { valid: false, error: "empty" };
  for (const segment of segments) {
    const result = validateFilename(segment);
    if (!result.valid) return result;
  }
  return { valid: true, sanitized: segments.join("/") };
}

/**
 * 搬运 `getValidationErrorMessage`（`app.js:7352-7373`）：返回 i18n key，由调用方 `t()`。
 *
 * 返回 key 而不是文案的理由：旧版的 `t()` 是在**取错误时**调的，新版把 `t()` 留在渲染期，
 * 两者的可访问名相同；但返回 key 让「文案来自词表」这件事可以在单测里被断言
 * （哨兵字典下 `t(key)` 与 `key` 字面量不同）。
 *
 * 合法结果返回**空串**：调用方据此决定是否渲染错误槽——返回一个 key 会让没有错误的
 * 表单看起来像失败了。
 */
export function validationErrorMessageKey(validation: ValidationResult, kind: "note" | "folder"): string {
  if (validation.valid) return "";
  switch (validation.error) {
    case "empty":
      return kind === "note" ? "notes.empty_name" : "folders.invalid_name";
    case "forbidden_chars":
      return "validation.forbidden_chars";
    case "reserved_name":
      return "validation.reserved_name";
    case "invalid_dot":
      return "validation.invalid_dot";
    case "trailing_dot_space":
      return "validation.trailing_dot_space";
    default:
      return kind === "note" ? "notes.invalid_name" : "folders.invalid_name";
  }
}
