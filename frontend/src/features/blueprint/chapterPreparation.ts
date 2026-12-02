/**
 * 新建章节的准备规则（B07）。
 *
 * 这里只放**纯函数**：标题规范化与安全 Markdown 路径。原因很实际 —— 路径是作者可见的
 * 身份（`chapters.note_path` 有 UNIQUE 约束，也是文稿树里的位置），如果这一步写错，后面
 * 「打开本章蓝图/打开正文」都会指错文件。所以规则单独一处、可单测，不埋在组件里。
 *
 * 明确不做的事：不创建「计划章节」这种第二身份（蓝图与真实章一一对应）、不写正文内容、
 * 不生成/绑定会话。
 */

const FOLDER = '章节';
const FALLBACK_TITLE = '未命名章节';
const MAX_TITLE_CHARS = 120;
// Windows 与 macOS 都不接受的字符，另加路径分隔符与控制字符。
// 控制字符是**故意**要匹配的（文件名里出现它们会坏掉），所以不需要 no-control-regex 豁免：
// 当前 lint 配置只上 `tseslint.configs.recommended`，不含 ESLint core 的 recommended。
const UNSAFE = /[\\/:*?"<>|\u0000-\u001f]/gu;

export function chapterTitleFromInput(raw: string): string {
  const trimmed = (raw ?? '').replace(/\s+/gu, ' ').trim();
  if (!trimmed) return FALLBACK_TITLE;
  return trimmed.slice(0, MAX_TITLE_CHARS);
}

/** 标题 → 文件名主干；空、纯符号或全被过滤时回落到未命名章节。 */
export function chapterFileStem(title: string): string {
  const cleaned = chapterTitleFromInput(title)
    .replace(UNSAFE, '')
    .replace(/^[.\s]+|[.\s]+$/gu, '')
    .replace(/\s+/gu, ' ')
    .trim();
  return cleaned || FALLBACK_TITLE;
}

/**
 * 安全的 Markdown 路径：`章节/<stem>.md`，与既有路径冲突时加 `-2`、`-3`…
 * `existingPaths` 由调用方从真实章节目录传入（不是猜的）。
 */
export function chapterNotePath(title: string, existingPaths: readonly string[]): string {
  const taken = new Set(existingPaths.map((path) => path.replace(/\\/gu, '/')));
  const stem = chapterFileStem(title);
  let candidate = `${FOLDER}/${stem}.md`;
  let suffix = 2;
  while (taken.has(candidate)) {
    candidate = `${FOLDER}/${stem}-${suffix}.md`;
    suffix += 1;
  }
  return candidate;
}

export function newOperationId(): string {
  return globalThis.crypto?.randomUUID?.() ?? `op_${Date.now()}_${Math.random().toString(16).slice(2)}`;
}
