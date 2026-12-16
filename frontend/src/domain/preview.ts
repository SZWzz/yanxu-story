import DOMPurify from 'dompurify';
import { Marked } from 'marked';

/**
 * Safe Markdown preview rendering (T11, main plan §8: 图片、链接和附件协议有白名单).
 *
 * The pipeline is deliberately ordered so the sanitizer has the last word:
 * marked → parsed into an inert <template> → our own link/asset policy pass, which
 * only ever *removes* or *rewrites* a URL into a form we generated → DOMPurify.
 *
 * Nothing in the result is allowed to navigate the app or fetch a remote asset:
 * document and attachment links carry `data-preview-*` and a harmless in-page hash,
 * and only http/https links keep a real href.
 */

export type ResolvedPath =
  | { ok: true; path: string }
  | { ok: false; reason: 'outside-project' | 'absolute' };

const WIKI_SCHEME = 'storyide:';

/**
 * Internal and attachment links need a focusable, keyboard-reachable element but
 * must never navigate. Their real target lives in `data-preview-target`, and the
 * hash below is a fixed inert value so no path ever leaks into the URL.
 */
export const PREVIEW_DOC_HREF = '#doc';
export const PREVIEW_ATTACHMENT_HREF = '#attachment';

/** Extensions the media route will serve; anything else is an attachment, not a preview. */
const MEDIA_EXTENSIONS = new Set([
  '.png',
  '.jpg',
  '.jpeg',
  '.gif',
  '.webp',
  '.svg',
  '.bmp',
  '.avif',
  '.mp3',
  '.wav',
  '.m4a',
  '.ogg',
  '.mp4',
  '.mov',
  '.webm',
  '.pdf',
]);

export interface PreviewContext {
  /** Path of the document being previewed, used to resolve relative links. */
  currentPath: string;
  projectId: string;
}

export function resolveProjectPath(currentPath: string, target: string): ResolvedPath {
  const cleaned = target.replace(/\\/g, '/').trim();
  if (cleaned === '') return { ok: false, reason: 'absolute' };
  if (cleaned.startsWith('/') || /^[a-z]:/i.test(cleaned)) return { ok: false, reason: 'absolute' };

  const segments = (dirname(currentPath).split('/').filter(Boolean) as string[]).concat(
    cleaned.split('/'),
  );
  const resolved: string[] = [];
  for (const segment of segments) {
    if (segment === '' || segment === '.') continue;
    if (segment === '..') {
      if (resolved.length === 0) return { ok: false, reason: 'outside-project' };
      resolved.pop();
      continue;
    }
    resolved.push(segment);
  }
  if (resolved.length === 0) return { ok: false, reason: 'outside-project' };
  return { ok: true, path: resolved.join('/') };
}

function dirname(path: string): string {
  const index = path.lastIndexOf('/');
  return index === -1 ? '' : path.slice(0, index);
}

function extensionOf(path: string): string {
  const name = path.slice(path.lastIndexOf('/') + 1);
  const dot = name.lastIndexOf('.');
  return dot <= 0 ? '' : name.slice(dot).toLowerCase();
}

export function mediaUrl(projectId: string, relativePath: string): string {
  const encoded = relativePath
    .split('/')
    .map((segment) => encodeURIComponent(segment))
    .join('/');
  return `/api/media/${encoded}?project_id=${encodeURIComponent(projectId)}`;
}

const marked = new Marked({ gfm: true, breaks: false, pedantic: false });

/** `[[目标]]` / `[[目标|别名]]` become project-document links before marked sees them. */
function expandWikiLinks(source: string): string {
  return source.replace(/\[\[([^\[\]\n]+)\]\]/g, (_match, inner: string) => {
    const separator = inner.indexOf('|');
    const target = (separator === -1 ? inner : inner.slice(0, separator)).trim();
    const alias = separator === -1 ? '' : inner.slice(separator + 1).trim();
    const label = (alias || target).replace(/([\\[\]])/g, '\\$1');
    if (target === '') return _match;
    return `[${label}](${WIKI_SCHEME}${encodeURIComponent(target)})`;
  });
}

const ALLOWED_TAGS = [
  'a',
  'p',
  'br',
  'hr',
  'h1',
  'h2',
  'h3',
  'h4',
  'h5',
  'h6',
  'strong',
  'em',
  'b',
  'i',
  'u',
  's',
  'del',
  'ins',
  'mark',
  'sup',
  'sub',
  'span',
  'div',
  'ul',
  'ol',
  'li',
  'blockquote',
  'code',
  'pre',
  'table',
  'thead',
  'tbody',
  'tfoot',
  'tr',
  'th',
  'td',
  'img',
  'input',
];

const ALLOWED_ATTR = [
  'href',
  'src',
  'alt',
  'title',
  'id',
  'class',
  'colspan',
  'rowspan',
  'align',
  'checked',
  'disabled',
  'type',
  'target',
  'rel',
  'loading',
  'data-preview-link',
  'data-preview-target',
  'data-preview-src',
  'data-preview-reason',
];

function blockedElement(kind: 'link' | 'image', reason: string, label: string): HTMLElement {
  const span = document.createElement('span');
  span.setAttribute('data-preview-link', 'blocked');
  span.setAttribute('data-preview-reason', `${kind}:${reason}`);
  span.setAttribute('class', 'preview-blocked');
  span.textContent = label;
  return span;
}

function schemeOf(value: string): string {
  const match = /^([a-z][a-z0-9+.-]*):/i.exec(value.trim());
  return match ? match[1].toLowerCase() : '';
}

/** marked percent-encodes what the author wrote, so the raw attribute is not the project path. */
function decodeUrl(value: string): string {
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

function rewriteAnchors(root: DocumentFragment, context: PreviewContext) {
  const anchors = [...root.querySelectorAll<HTMLAnchorElement>('a[href]')];
  const headings = new Map<string, string>();
  let headingIndex = 0;
  for (const heading of root.querySelectorAll<HTMLElement>('h1,h2,h3,h4,h5,h6')) {
    headingIndex += 1;
    const id = `preview-heading-${headingIndex}`;
    heading.setAttribute('id', id);
    const text = (heading.textContent ?? '').trim();
    if (!headings.has(text.toLowerCase())) headings.set(text.toLowerCase(), id);
  }

  for (const anchor of anchors) {
    const raw = anchor.getAttribute('href') ?? '';
    const label = anchor.textContent ?? raw;
    anchor.removeAttribute('target');
    anchor.removeAttribute('rel');

    if (raw.startsWith(WIKI_SCHEME)) {
      const target = decodeUrl(raw.slice(WIKI_SCHEME.length));
      anchor.removeAttribute('href');
      applyDocumentLink(anchor, target, label);
      continue;
    }

    if (raw.startsWith('#')) {
      const name = decodeURIComponent(raw.slice(1));
      anchor.removeAttribute('href');
      const id = headings.get(name.trim().toLowerCase());
      anchor.setAttribute('data-preview-link', 'anchor');
      anchor.setAttribute('data-preview-target', name);
      if (id) anchor.setAttribute('href', `#${id}`);
      continue;
    }

    const scheme = schemeOf(raw);
    if (scheme === 'http' || scheme === 'https') {
      anchor.setAttribute('data-preview-link', 'external');
      anchor.setAttribute('target', '_blank');
      anchor.setAttribute('rel', 'noopener noreferrer nofollow');
      continue;
    }
    if (scheme !== '') {
      anchor.replaceWith(blockedElement('link', 'protocol', label));
      continue;
    }

    anchor.removeAttribute('href');
    const resolved = resolveProjectPath(context.currentPath, decodeUrl(raw));
    if (!resolved.ok) {
      anchor.replaceWith(blockedElement('link', resolved.reason, label));
      continue;
    }
    applyDocumentLink(anchor, resolved.path, label);
  }
}

function applyDocumentLink(anchor: HTMLElement, path: string, label: string) {
  const extension = extensionOf(path);
  if (extension === '' || extension === '.md') {
    const documentPath = extension === '.md' ? path : `${path}.md`;
    anchor.setAttribute('data-preview-link', 'internal');
    anchor.setAttribute('data-preview-target', documentPath);
    anchor.setAttribute('href', PREVIEW_DOC_HREF);
    return;
  }
  anchor.setAttribute('data-preview-link', 'attachment');
  anchor.setAttribute('data-preview-target', path);
  anchor.setAttribute('href', PREVIEW_ATTACHMENT_HREF);
  if (!label.trim()) anchor.textContent = path;
}

function rewriteImages(root: DocumentFragment, context: PreviewContext) {
  for (const image of [...root.querySelectorAll<HTMLImageElement>('img[src]')]) {
    const raw = image.getAttribute('src') ?? '';
    const label = (image.getAttribute('alt') ?? '').trim() || '图片';
    image.removeAttribute('title');

    const source = raw.startsWith(WIKI_SCHEME)
      ? decodeUrl(raw.slice(WIKI_SCHEME.length))
      : decodeUrl(raw);
    const scheme = schemeOf(source);
    if (scheme !== '') {
      // A remote asset would break the offline promise; anything else is an unknown protocol.
      image.replaceWith(
        blockedElement('image', scheme === 'http' || scheme === 'https' ? 'remote' : 'protocol', label),
      );
      continue;
    }
    const resolved = resolveProjectPath(context.currentPath, source);
    if (!resolved.ok) {
      image.replaceWith(blockedElement('image', resolved.reason, label));
      continue;
    }
    if (!MEDIA_EXTENSIONS.has(extensionOf(resolved.path))) {
      image.replaceWith(blockedElement('image', 'unsupported-type', label));
      continue;
    }
    image.setAttribute('src', mediaUrl(context.projectId, resolved.path));
    image.setAttribute('data-preview-src', resolved.path);
    image.setAttribute('loading', 'lazy');
  }
}

export interface PreviewOptions {
  /**
   * 文档预览把开头 YAML frontmatter 画成"文档属性"块（2026-12-13 评审 P1）。
   *
   * 以前它被当成正文段落，`tags: [...] story_role: …` 和规则条目混在一起。对话回答
   * 不传这一项：答案不是文档，开头三横线不该被吞掉。
   */
  frontmatter?: boolean;
}

function escapeHtml(value: string): string {
  return value
    .replace(/&/gu, '&amp;')
    .replace(/</gu, '&lt;')
    .replace(/>/gu, '&gt;')
    .replace(/"/gu, '&quot;');
}

function frontmatterBlock(source: string): string | null {
  const match = /^---\r?\n([\s\S]*?)\r?\n---[ \t]*(?:\r?\n|$)/u.exec(source);
  if (!match) return null;
  const rows = match[1]
    .split(/\r?\n/u)
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const separator = line.indexOf(':');
      const key = separator === -1 ? line : line.slice(0, separator).trim();
      const value = separator === -1 ? '' : line.slice(separator + 1).trim();
      return `<p><span class="preview-frontmatter-key">${escapeHtml(key)}</span><span class="preview-frontmatter-value">${escapeHtml(value)}</span></p>`;
    });
  if (rows.length === 0) return null;
  return `<div class="preview-frontmatter" aria-label="文档属性">${rows.join('')}</div>`;
}

function bodyWithoutFrontmatter(source: string): string {
  const match = /^---\r?\n([\s\S]*?)\r?\n---[ \t]*(?:\r?\n|$)/u.exec(source);
  return match ? source.slice(match[0].length) : source;
}

export function renderPreview(source: string, context: PreviewContext, options: PreviewOptions = {}): string {
  const frontmatter = options.frontmatter ? frontmatterBlock(source) : null;
  const body = options.frontmatter ? bodyWithoutFrontmatter(source) : source;
  const parsed = marked.parse(expandWikiLinks(body), { async: false }) as string;
  // A <template> parses the markup without executing or fetching anything.
  const holder = document.createElement('template');
  holder.innerHTML = (frontmatter ?? '') + parsed;
  rewriteImages(holder.content, context);
  rewriteAnchors(holder.content, context);
  return DOMPurify.sanitize(holder.innerHTML, {
    ALLOWED_TAGS,
    ALLOWED_ATTR,
    ALLOW_DATA_ATTR: true,
    ALLOW_ARIA_ATTR: false,
    KEEP_CONTENT: true,
  }) as string;
}
