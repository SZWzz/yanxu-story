import { describe, expect, it } from 'vitest';

import { mediaUrl, renderPreview, resolveProjectPath } from './preview';

describe('resolveProjectPath', () => {
  it('resolves a sibling document against the current folder', () => {
    expect(resolveProjectPath('章节/第一章.md', '第二章.md')).toEqual({
      ok: true,
      path: '章节/第二章.md',
    });
  });

  it('resolves a parent-relative document', () => {
    expect(resolveProjectPath('章节/子目录/第三节.md', '../第一章.md')).toEqual({
      ok: true,
      path: '章节/第一章.md',
    });
  });

  it('refuses a root-absolute target because it could address another project', () => {
    expect(resolveProjectPath('章节/第一章.md', '/资料/年表.md')).toEqual({
      ok: false,
      reason: 'absolute',
    });
  });

  it('refuses a path that leaves the project', () => {
    expect(resolveProjectPath('章节/第一章.md', '../../etc/passwd')).toEqual({
      ok: false,
      reason: 'outside-project',
    });
    expect(resolveProjectPath('根.md', '../秘密.md')).toEqual({ ok: false, reason: 'outside-project' });
  });

  it('refuses a Windows drive path', () => {
    expect(resolveProjectPath('根.md', 'C:/Windows/system32')).toEqual({
      ok: false,
      reason: 'absolute',
    });
  });
});

describe('mediaUrl', () => {
  it('points at the project-scoped media route and encodes each segment', () => {
    expect(mediaUrl('p1', 'assets/角色 卡.png')).toBe(
      '/api/media/assets/%E8%A7%92%E8%89%B2%20%E5%8D%A1.png?project_id=p1',
    );
  });

  it('keeps the project id out of the encoded path', () => {
    expect(mediaUrl('p2', 'a/b/c.jpg')).toBe('/api/media/a/b/c.jpg?project_id=p2');
  });
});

function hrefsOf(html: string) {
  // Attribute names are matched at a boundary so data-preview-* cannot count as one.
  return [...html.matchAll(/(?:^|\s)href="([^"]*)"/g)].map((match) => match[1]);
}
function srcsOf(html: string) {
  return [...html.matchAll(/(?:^|\s)src="([^"]*)"/g)].map((match) => match[1]);
}

describe('renderPreview', () => {
  it('renders prose, headings and lists as markup', () => {
    const html = renderPreview('# 第一章\n\n正文。\n\n- 甲\n- 乙\n', {
      currentPath: '章节/第一章.md',
      projectId: 'p1',
    });
    expect(html).toContain('<h1');
    expect(html).toContain('第一章');
    expect(html).toContain('<li>甲</li>');
  });

  it('renders document frontmatter as a metadata block instead of body prose', () => {
    const source = '---\ntags: ["世界设定"]\nstory_role: 世界\nformat_version: 1\n---\n\n# 世界设定\n\n正文。\n';
    const html = renderPreview(source, { currentPath: '世界.md', projectId: 'p1' }, { frontmatter: true });

    expect(html).toContain('class="preview-frontmatter"');
    expect(html).toContain('preview-frontmatter-key');
    expect(html).toContain('story_role');
    // 属性块之外，正文照常渲染，frontmatter 不再作为段落出现。
    expect(html).toContain('<h1');
    expect(html).not.toContain('<p>---</p>');
    expect(html).not.toContain('format_version: 1');
  });

  it('leaves frontmatter alone for chat answers', () => {
    const html = renderPreview('---\nnot: metadata\n---\n\n回答。', { currentPath: '', projectId: 'p1' });
    expect(html).not.toContain('preview-frontmatter');
    expect(html).toContain('回答。');
  });

  it('drops script elements and event handler attributes', () => {
    const html = renderPreview(
      '<script>alert(1)</script>\n\n<img src=x onerror=alert(2)>\n\n<div onclick="alert(3)">文字</div>\n',
      { currentPath: 'x.md', projectId: 'p1' },
    );
    expect(html).not.toContain('<script');
    expect(html.toLowerCase()).not.toContain('onerror');
    expect(html.toLowerCase()).not.toContain('onclick');
    expect(html).toContain('文字');
  });

  it('neutralises the dangerous URL schemes instead of shipping them to the DOM', () => {
    for (const url of [
      'javascript:alert(1)',
      'data:text/html,<script>alert(1)</script>',
      'file:///etc/passwd',
      'vbscript:msgbox(1)',
      'mailto:someone@example.com',
    ]) {
      const html = renderPreview(`[点我](${url})`, { currentPath: 'x.md', projectId: 'p1' });
      expect(htmls(html)).not.toMatch(/(javascript|data|file|vbscript|mailto):/i);
      expect(html).toContain('data-preview-link="blocked"');
    }
  });

  it('does not load a remote image', () => {
    const html = renderPreview('![封面](https://evil.example/a.png)', {
      currentPath: 'x.md',
      projectId: 'p1',
    });
    expect(srcsOf(html)).toHaveLength(0);
    expect(html).not.toContain('evil.example');
    expect(html).toContain('data-preview-link="blocked"');
  });

  it('loads a project image through the authenticated media route', () => {
    const html = renderPreview('![封面](assets/图.png)', {
      currentPath: '章节/第一章.md',
      projectId: 'p1',
    });
    expect(srcsOf(html)).toEqual([
      '/api/media/%E7%AB%A0%E8%8A%82/assets/%E5%9B%BE.png?project_id=p1',
    ]);
    expect(html).toContain('data-preview-src="章节/assets/图.png"');
  });

  it('refuses an image that escapes the project', () => {
    const html = renderPreview('![越界](../../../etc/passwd.png)', {
      currentPath: 'x.md',
      projectId: 'p1',
    });
    expect(srcsOf(html)).toHaveLength(0);
    expect(html).toContain('data-preview-link="blocked"');
  });

  it('keeps a document link inside the app and resolves it against the project', () => {
    const html = renderPreview('[第二章](第二章.md)', {
      currentPath: '章节/第一章.md',
      projectId: 'p1',
    });
    expect(hrefsOf(html)).toEqual(['#doc']);
    expect(html).toContain('data-preview-target="章节/第二章.md"');
    expect(html).toContain('data-preview-link="internal"');
  });

  it('renders a wikilink as a project document link', () => {
    const html = renderPreview('见 [[角色/张三]] 和 [[角色/李四|小李]]。', {
      currentPath: 'x.md',
      projectId: 'p1',
    });
    expect(html).toContain('data-preview-target="角色/张三.md"');
    expect(html).toContain('data-preview-target="角色/李四.md"');
    expect(html).toContain('小李');
  });

  it('marks a same-document anchor so the preview can scroll to it', () => {
    const html = renderPreview('[小节](#三、伏笔)', { currentPath: 'x.md', projectId: 'p1' });
    expect(html).toContain('data-preview-link="anchor"');
    expect(html).toContain('data-preview-target="三、伏笔"');
  });

  it('keeps a real http link clickable but never as a same-origin navigation', () => {
    const html = renderPreview('[资料](https://example.com/a)', {
      currentPath: 'x.md',
      projectId: 'p1',
    });
    expect(hrefsOf(html)).toEqual(['https://example.com/a']);
    expect(html).toContain('data-preview-link="external"');
    expect(html).toContain('rel="noopener noreferrer nofollow"');
    expect(html).toContain('target="_blank"');
  });

  it('treats a non-markdown project file as an attachment', () => {
    const html = renderPreview('[录音](media/第1章.mp3)', {
      currentPath: '章节/第一章.md',
      projectId: 'p1',
    });
    expect(html).toContain('data-preview-link="attachment"');
    expect(html).toContain('data-preview-target="章节/media/第1章.mp3"');
  });

  it('escapes text that only looks like markup', () => {
    const html = renderPreview('a < b 以及 10 > 2', {
      currentPath: 'x.md',
      projectId: 'p1',
    });
    expect(html).toContain('a &lt; b');
    expect(html).toContain('10 &gt; 2');
  });

  it('drops an unknown element and keeps its visible text', () => {
    const html = renderPreview('<notatag>文字</notatag>', {
      currentPath: 'x.md',
      projectId: 'p1',
    });
    expect(html).not.toContain('<notatag');
    expect(html).toContain('文字');
  });

  it('renders an empty document as empty output', () => {
    expect(renderPreview('', { currentPath: 'x.md', projectId: 'p1' })).toBe('');
  });

  it('strips raw data-preview-* and arbitrary data-* attributes from untrusted HTML', () => {
    const html = renderPreview(
      '<span data-preview-link="internal" data-preview-target="../secret.md" data-evil="1">伪造链接</span>',
      { currentPath: 'x.md', projectId: 'p1' },
    );
    expect(html).not.toContain('data-preview-link');
    expect(html).not.toContain('data-preview-target');
    expect(html).not.toContain('data-evil');
    expect(html).toContain('伪造链接');
  });

  it('preserves data-code-lang generated by wrapCodeBlocks', () => {
    const html = renderPreview('```ts\nconst x = 1;\n```', {
      currentPath: 'x.md',
      projectId: 'p1',
    });
    expect(html).toContain('data-code-lang="ts"');
  });

  it('handles malformed percent-encoded hash anchors without throwing', () => {
    const html = renderPreview('[坏锚点](#%E0%A4%A)', {
      currentPath: 'x.md',
      projectId: 'p1',
    });
    expect(html).toContain('data-preview-link="anchor"');
    expect(html).toContain('坏锚点');
  });
});

describe('renderPreview controlled app links', () => {
  const context = { currentPath: 'x.md', projectId: 'p1' };

  it('keeps blocking yanxu links in document previews by default', () => {
    const html = renderPreview('[提案](yanxu://version/proposals?proposal=bp_1)', context);
    expect(html).toContain('data-preview-link="blocked"');
    expect(html).not.toContain('data-preview-link="app"');
    expect(html).not.toContain('yanxu://');
  });

  it('allows a valid yanxu link only when the caller opts in', () => {
    const html = renderPreview(
      '[提案](yanxu://version/proposals?proposal=bp_1)',
      context,
      { allowAppLinks: true },
    );
    expect(html).toContain('href="#app"');
    expect(html).toContain('data-preview-link="app"');
    expect(html).toContain('data-preview-target="yanxu://version/proposals?proposal=bp_1"');
    expect(html).not.toContain('data-preview-link="blocked"');
  });

  it('degrades invalid or forged yanxu links to plain text when opted in', () => {
    for (const raw of [
      'yanxu://version/proposals?project_id=other',
      'yanxu://version/proposals?proposal=../secret',
      'yanxu://unknown/route',
    ]) {
      const html = renderPreview(`[提案](${raw})`, context, { allowAppLinks: true });
      expect(html, raw).not.toContain('<a');
      expect(html, raw).not.toContain('data-preview-link');
      expect(html, raw).toContain('提案');
    }
  });

  it('still blocks dangerous protocols and forged raw HTML when app links are allowed', () => {
    for (const raw of ['javascript:alert(1)', 'file:///etc/passwd', 'data:text/html,<script>alert(1)</script>']) {
      const html = renderPreview(`[点我](${raw})`, context, { allowAppLinks: true });
      expect(html).toContain('data-preview-link="blocked"');
      expect(html).not.toContain('data-preview-link="app"');
    }
    const forged = renderPreview(
      '<a href="https://example.com" data-preview-link="app" data-preview-target="yanxu://delivery">伪造</a>',
      context,
      { allowAppLinks: true },
    );
    expect(forged).not.toContain('data-preview-link="app"');
    expect(forged).not.toContain('data-preview-target');
  });
});

function htmls(html: string) {
  // Guard against a test that silently asserts on an empty string.
  expect(html.length).toBeGreaterThan(0);
  return html;
}
