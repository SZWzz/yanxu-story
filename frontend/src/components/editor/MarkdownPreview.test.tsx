import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

import { MarkdownPreview } from './MarkdownPreview';

function mount(source: string, overrides: Partial<Parameters<typeof MarkdownPreview>[0]> = {}) {
  const props = {
    source,
    currentPath: '章节/第一章.md',
    projectId: 'alpha',
    onOpenDocument: vi.fn(),
    onOpenAttachment: vi.fn(),
    onBlocked: vi.fn(),
    ...overrides,
  };
  const { container } = render(<MarkdownPreview {...props} />);
  return { props, container };
}

describe('MarkdownPreview surface', () => {
  it('renders the document read-only and labelled', () => {
    const { container } = mount('# 第一章\n\n正文。');
    const region = screen.getByRole('document', { name: 'Markdown 预览' });
    expect(container.querySelector('h1')?.textContent).toBe('第一章');
    expect(region.getAttribute('contenteditable')).toBeNull();
  });

  it('executes nothing that the document smuggled in', () => {
    const spy = vi.fn();
    (globalThis as Record<string, unknown>).__previewPwned = spy;
    const { container } = mount(
      '<img src=x onerror="__previewPwned()">\n\n<script>__previewPwned()</script>\n\n<script src="https://evil.example/a.js"></script>\n',
    );
    expect(container.querySelectorAll('script')).toHaveLength(0);
    expect(container.innerHTML.toLowerCase()).not.toContain('onerror');
    expect(spy).not.toHaveBeenCalled();
    delete (globalThis as Record<string, unknown>).__previewPwned;
  });

  it('loads no remote asset in the live DOM', () => {
    const { container } = mount('![远](https://evil.example/a.png)\n\n![越界](../../../etc/passwd.png)');
    const images = [...container.querySelectorAll('img')];
    expect(images).toHaveLength(0);
    expect(container.textContent).toContain('远');
    expect(container.textContent).toContain('越界');
  });

  it('opens a project image through the scoped media route', () => {
    const { container } = mount('![封面](assets/图.png)');
    const image = container.querySelector('img');
    expect(image?.getAttribute('src')).toBe(
      '/api/media/%E7%AB%A0%E8%8A%82/assets/%E5%9B%BE.png?project_id=alpha',
    );
  });

  it('routes an internal document click to the app and never to the browser', () => {
    const { props, container } = mount('[第二章](第二章.md)');
    const link = container.querySelector('a')!;
    const event = new MouseEvent('click', { bubbles: true, cancelable: true });
    link.dispatchEvent(event);

    expect(props.onOpenDocument).toHaveBeenCalledWith('章节/第二章.md');
    expect(event.defaultPrevented).toBe(true);
    // The href is a fixed inert hash, so a middle click cannot navigate away.
    expect(link.getAttribute('href')).toBe('#doc');
  });

  it('routes a wikilink to its registered document path', () => {
    const { props, container } = mount('[[角色/张三]]');
    fireEvent.click(container.querySelector('a')!);
    expect(props.onOpenDocument).toHaveBeenCalledWith('角色/张三.md');
  });

  it('routes an attachment click to the media handler', () => {
    const { props, container } = mount('[录音](media/第1章.mp3)');
    fireEvent.click(container.querySelector('a')!);
    expect(props.onOpenAttachment).toHaveBeenCalledWith('章节/media/第1章.mp3');
  });

  it('reports a blocked target instead of swallowing the click', () => {
    const { props, container } = mount('[危险](javascript:alert(1))');
    const anchor = container.querySelector('[data-preview-link="blocked"]')!;
    expect(anchor.getAttribute('href')).toBeNull();
    fireEvent.click(anchor);
    expect(props.onBlocked).toHaveBeenCalledWith('link:protocol');
  });

  it('scrolls a same-document anchor without calling the handlers', () => {
    const { props, container } = mount('# 三、伏笔\n\n[跳到小节](#三、伏笔)');
    const heading = container.querySelector('h1');
    const link = container.querySelector('a')!;
    expect(heading?.id).toBeTruthy();
    expect(link.getAttribute('href')).toBe(`#${heading?.id}`);
    fireEvent.click(link);
    expect(props.onOpenDocument).not.toHaveBeenCalled();
    expect(props.onBlocked).not.toHaveBeenCalled();
  });

  it('re-renders when the draft changes because the preview follows the buffer', () => {
    const { container, rerender } = render(
      <MarkdownPreview
        source="第一版"
        currentPath="x.md"
        projectId="alpha"
        onOpenDocument={vi.fn()}
        onOpenAttachment={vi.fn()}
        onBlocked={vi.fn()}
      />,
    );
    expect(container.textContent?.trim()).toBe("第一版");
    rerender(
      <MarkdownPreview
        source="第二版"
        currentPath="x.md"
        projectId="alpha"
        onOpenDocument={vi.fn()}
        onOpenAttachment={vi.fn()}
        onBlocked={vi.fn()}
      />,
    );
    expect(container.textContent?.trim()).toBe("第二版");
  });

  it('uses a borderless paper surface and honors reading preferences in manuscript mode', () => {
    const { container } = mount('# 第一章\n\n正文段落。', {
      manuscript: true,
      indentFirstLine: true,
      paragraphGap: 'large',
    });
    const surface = container.querySelector('.markdown-preview')!;
    expect(surface.className).toContain('markdown-preview--manuscript');
    expect(surface.className).toContain('markdown-preview--indent-first-line');
    expect(surface.className).toContain('markdown-preview--gap-large');
    expect(surface.className).not.toContain('bg-field');
    expect(surface.className).not.toContain('shadow-inset-field');
    expect(surface.className).not.toContain('rounded-control');
  });

  it('does not route a spoofed non-anchor element with data-preview-link="internal"', () => {
    const { props, container } = mount('<span data-preview-link="internal" data-preview-target="../secret.md">假链接</span>');
    fireEvent.click(container.querySelector('span')!);
    expect(props.onOpenDocument).not.toHaveBeenCalled();
  });

  it('renders malformed hash anchors without crashing', () => {
    const { container } = mount('[坏锚点](#%E0%A4%A)');
    expect(container.textContent).toContain('坏锚点');
  });
});
