import { describe, expect, it, vi } from 'vitest';
import { useState } from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { PromptBar, type PromptBarProps } from './PromptBar';
import type { ComposerAutocompleteItem } from './ComposerAutocomplete';

function renderBar(overrides: Partial<PromptBarProps> = {}) {
  const props: PromptBarProps = {
    value: '',
    onChange: vi.fn(),
    onSubmit: vi.fn(),
    contexts: [],
    onRemoveContext: vi.fn(),
    modelSummary: { label: 'deepseek · deepseek-chat', tone: 'ok' },
    onOpenSettings: vi.fn(),
    ...overrides,
  };
  render(<PromptBar {...props} />);
  return props;
}

describe('PromptBar', () => {

  it('renders a plugin footer below the composer card only when supplied', () => {
    renderBar();
    expect(screen.queryByTestId('composer-footer')).toBeNull();

    cleanup();
    renderBar({ footer: <span>余 $12.00 · 5h $8.00</span> });
    const footer = screen.getByTestId('composer-footer');
    expect(footer.textContent).toContain('余 $12.00');
    expect(screen.getByTestId('composer').contains(footer)).toBe(false);
  });

  it('不再常驻输入字数：字数是可推导的，窄栏里它占的位置比它值钱', () => {
    // 设计规范规则 11。作者 2026-10-06 审设计稿时点掉的那一格。
    renderBar({ value: '把结尾改得更克制' });
    expect(screen.queryByText(/\d+ 字/)).toBeNull();
  });

  it('refuses to send an empty or whitespace draft', () => {
    const props = renderBar({ value: '   ' });
    const send = screen.getByRole('button', { name: '发送' });
    expect((send as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(send);
    expect(props.onSubmit).not.toHaveBeenCalled();
  });

  it('sends the trimmed draft and keeps it, leaving clearing to the caller', () => {
    const props = renderBar({ value: '  把结尾改得更克制  ' });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    expect(props.onSubmit).toHaveBeenCalledWith('把结尾改得更克制');
  });

  it('创作输入区聚焦时不显示选中框', () => {
    renderBar();
    const box = screen.getByLabelText('创作要求');
    expect(box.className).toContain('focus-visible:outline-none');
    expect(box.className).toContain('focus-visible:ring-0');
    expect(box.className).toContain('border-0');
  });

  it('创作输入区保留包裹外框，textarea 与外层同色', () => {
    renderBar();
    const composer = screen.getByTestId('composer');
    const box = screen.getByLabelText('创作要求');
    expect(composer.className).toContain('rounded-window');
    expect(composer.className).toContain('composer-pill-ring');
    expect(composer.firstElementChild?.className).toContain('bg-surface');
    expect(box.className).toContain('bg-transparent');
  });

  it('上下文圆环展示当前请求容量时不使用估算措辞', () => {
    renderBar({ contextUsage: { usedTokens: 1_234, contextWindow: 10_000 } });

    const tooltip = screen.getByRole('tooltip');
    expect(tooltip.textContent).toContain('上下文使用 12%');
    expect(tooltip.textContent).toContain('1,234 / 10,000 tokens');
    expect(tooltip.textContent).not.toMatch(/估算|约/);
  });

  it('窗口未知时显示 token 数并明确容量未知，不伪造百分比', () => {
    renderBar({ contextUsage: { usedTokens: 1_234, contextWindow: null } });

    const ring = screen.getByRole('progressbar', { name: '上下文使用' });
    expect(ring.getAttribute('aria-valuenow')).toBeNull();
    expect(ring.getAttribute('aria-valuetext')).toContain('1,234 tokens');
    expect(ring.getAttribute('aria-valuetext')).toContain('上下文容量未知');
  });

  it('上下文事件缺口时将圆环标记为未知而不是 0%', () => {
    renderBar({ contextUsage: { usedTokens: null, contextWindow: 32_000, state: 'unknown' } });

    const ring = screen.getByRole('progressbar', { name: '上下文使用' });
    expect(ring.getAttribute('aria-valuenow')).toBeNull();
    expect(ring.getAttribute('aria-valuetext')).toContain('当前上下文用量暂不可用');
    expect(ring.getAttribute('aria-valuetext')).toContain('32,000 tokens');
    expect(ring.getAttribute('aria-valuetext')).not.toMatch(/估算|约|0%/);
  });

  it('创作输入区随内容自动增高，不提供手动拖动', () => {
    renderBar();
    const box = screen.getByLabelText('创作要求') as HTMLTextAreaElement;
    Object.defineProperty(box, 'scrollHeight', { configurable: true, value: 104 });

    expect(box.className).toContain('resize-none');
    fireEvent.change(box, { target: { value: '第一行\n第二行' } });

    expect(box.style.height).toBe('104px');
    expect(box.style.overflowY).toBe('hidden');
  });

  it('创作输入区达到最大高度后改为在框内滚动', () => {
    renderBar();
    const box = screen.getByLabelText('创作要求') as HTMLTextAreaElement;
    Object.defineProperty(box, 'scrollHeight', { configurable: true, value: 240 });

    fireEvent.change(box, { target: { value: '很多行内容' } });

    expect(box.style.height).toBe('160px');
    expect(box.style.overflowY).toBe('auto');
  });

  it('sends on Enter but not while an IME composition is open', () => {
    const props = renderBar({ value: '续写' });
    const box = screen.getByLabelText('创作要求');

    // Chinese input: Enter confirms a candidate, it must not fire the turn.
    fireEvent.keyDown(box, { key: 'Enter', isComposing: true });
    expect(props.onSubmit).not.toHaveBeenCalled();

    fireEvent.keyDown(box, { key: 'Enter' });
    expect(props.onSubmit).toHaveBeenCalledWith('续写');
  });

  it('opens slash suggestions, selects with the keyboard, and does not submit the prompt', () => {
    const onAutocompleteSelect = vi.fn();
    const onSubmit = vi.fn();
    renderBar({
      value: '/',
      onSubmit,
      autocompleteItems: [{ id: 'continue', label: '续写本章', group: '工作流' }],
      onAutocompleteSelect,
    });
    const box = screen.getByLabelText('创作要求');

    expect(screen.getByRole('listbox', { name: '命令建议' })).toBeTruthy();
    fireEvent.keyDown(box, { key: 'ArrowDown' });
    fireEvent.keyDown(box, { key: 'Enter' });

    expect(onAutocompleteSelect).toHaveBeenCalledWith('/', expect.objectContaining({ id: 'continue' }));
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it('opens slash suggestions when the input event reports a stale selectionStart of 0', () => {
    // Playwright fill() (and some paste/IME paths) can dispatch input while the
    // textarea still reports selectionStart=0 for the freshly inserted text.
    function Harness() {
      const [value, setValue] = useState('');
      return (
        <PromptBar
          value={value}
          onChange={setValue}
          onSubmit={vi.fn()}
          contexts={[]}
          onRemoveContext={vi.fn()}
          modelSummary={{ label: 'deepseek · deepseek-chat', tone: 'ok' }}
          onOpenSettings={vi.fn()}
          autocompleteItems={[{ id: 'target:chapter-details', label: '本章任务详情', group: '目标' }]}
          slashAutocompleteItems={[{ id: 'target:chapter-details', label: '本章任务详情', group: '目标' }]}
        />
      );
    }
    render(<Harness />);
    const box = screen.getByLabelText('创作要求') as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: '/', selectionStart: 0, selectionEnd: 0 } });
    expect(box.value).toBe('/');
    expect(screen.getByRole('listbox', { name: '命令建议' })).toBeTruthy();
    expect(screen.getByRole('option', { name: /本章任务详情/ })).toBeTruthy();
  });

  it('does not let a pending autocomplete caret move overwrite a newer cursor position', () => {
    const scheduled: FrameRequestCallback[] = [];
    vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => {
      scheduled.push(callback);
      return scheduled.length;
    });
    function Harness() {
      const [value, setValue] = useState('/');
      return (
        <PromptBar
          value={value}
          onChange={setValue}
          onSubmit={vi.fn()}
          contexts={[]}
          onRemoveContext={vi.fn()}
          modelSummary={{ label: 'deepseek · deepseek-chat', tone: 'ok' }}
          onOpenSettings={vi.fn()}
          autocompleteItems={[{ id: 'agent:pov:author', label: '知识范围 · 作者' }]}
          slashAutocompleteItems={[{ id: 'agent:pov:author', label: '知识范围 · 作者' }]}
          mentionAutocompleteItems={[{ id: 'source:entity-1', label: '人物参考' }]}
          onAutocompleteSelect={vi.fn()}
        />
      );
    }
    render(<Harness />);

    fireEvent.click(screen.getByRole('option', { name: '知识范围 · 作者' }));
    const input = screen.getByLabelText('创作要求') as HTMLTextAreaElement;
    fireEvent.change(input, { target: { value: '@人物参考' } });
    input.setSelectionRange(input.value.length, input.value.length);
    fireEvent.select(input);
    expect(input.selectionStart).toBe(input.value.length);

    scheduled.forEach((callback) => callback(0));

    expect(input.selectionStart).toBe(input.value.length);
    expect(screen.getByRole('listbox', { name: '项目资料建议' })).toBeTruthy();
    vi.unstubAllGlobals();
  });

  it('does not collapse a select-all range selection before a delayed autocomplete caret restore runs', () => {
    const scheduled: FrameRequestCallback[] = [];
    vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => {
      scheduled.push(callback);
      return scheduled.length;
    });
    function Harness() {
      const [value, setValue] = useState('@节');
      return (
        <PromptBar
          value={value}
          onChange={setValue}
          onSubmit={vi.fn()}
          contexts={[]}
          onRemoveContext={vi.fn()}
          modelSummary={{ label: '测试模型', tone: 'ok' }}
          onOpenSettings={vi.fn()}
          autocompleteItems={[{ id: 'member:pacing', label: '节奏编辑', displayToken: '@节奏编辑' }]}
          mentionAutocompleteItems={[{ id: 'member:pacing', label: '节奏编辑', displayToken: '@节奏编辑' }]}
          onAutocompleteSelect={vi.fn()}
        />
      );
    }
    try {
      render(<Harness />);
      fireEvent.click(screen.getByRole('option', { name: '节奏编辑' }));
      const input = screen.getByLabelText('创作要求') as HTMLTextAreaElement;
      expect(input.value).toBe('@节奏编辑 ');
      input.focus();
      input.setSelectionRange(0, input.value.length);

      scheduled.forEach((callback) => callback(0));

      expect(input.selectionStart).toBe(0);
      expect(input.selectionEnd).toBe(input.value.length);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('keeps focus in the dialog opened by an autocomplete command', () => {
    const scheduled: FrameRequestCallback[] = [];
    vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => {
      scheduled.push(callback);
      return scheduled.length;
    });
    function Harness() {
      const [value, setValue] = useState('/');
      const [open, setOpen] = useState(false);
      return <>
        <PromptBar value={value} onChange={setValue} onSubmit={vi.fn()}
          contexts={[]} onRemoveContext={vi.fn()}
          modelSummary={{ label: '测试模型', tone: 'ok' }} onOpenSettings={vi.fn()}
          autocompleteItems={[{ id: 'plan', label: '拟定执行计划' }]}
          onAutocompleteSelect={() => setOpen(true)} />
        {open && <div role="dialog" aria-label="拟定执行计划">
          <input aria-label="第 1 步标题" autoFocus />
        </div>}
      </>;
    }
    try {
      render(<Harness />);
      fireEvent.click(screen.getByRole('option', { name: '拟定执行计划' }));
      const title = screen.getByLabelText('第 1 步标题');
      fireEvent.change(title, { target: { value: '慢速读资料' } });
      scheduled.forEach(callback => callback(0));
      expect(document.activeElement).toBe(title);
      expect((title as HTMLInputElement).value).toBe('慢速读资料');
      expect((screen.getByLabelText('创作要求') as HTMLTextAreaElement).value).toBe('');
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('does not select or submit an autocomplete option while an IME candidate is composing', () => {
    const onAutocompleteSelect = vi.fn();
    const onSubmit = vi.fn();
    renderBar({
      value: '/',
      onSubmit,
      autocompleteItems: [{ id: 'continue', label: '续写本章' }],
      onAutocompleteSelect,
    });
    fireEvent.keyDown(screen.getByLabelText('创作要求'), { key: 'Enter', isComposing: true });

    expect(onAutocompleteSelect).not.toHaveBeenCalled();
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it('Shift+Enter inserts a newline instead of sending', () => {
    const props = renderBar({ value: '续写' });
    fireEvent.keyDown(screen.getByLabelText('创作要求'), { key: 'Enter', shiftKey: true });
    expect(props.onSubmit).not.toHaveBeenCalled();
  });

  it('removes a context chip by id', () => {
    const props = renderBar({ contexts: [{ id: 'c1', label: '第八章' }] });
    fireEvent.click(screen.getByRole('button', { name: '移除引用或选项 第八章' }));
    expect(props.onRemoveContext).toHaveBeenCalledWith('c1');
  });

  it('shows a server failure as text tied to the field', () => {
    renderBar({ error: '上一轮请求失败：provider_unavailable' });
    const alert = screen.getByRole('alert');
    expect(alert.textContent).toContain('provider_unavailable');
    expect(screen.getByLabelText('创作要求').getAttribute('aria-invalid')).toBe('true');
  });

  it('explains why it is disabled instead of pretending to work', () => {
    renderBar({ disabled: true, disabledReason: '尚未配置模型' });
    expect(screen.getByRole('button', { name: '发送' }).hasAttribute('disabled')).toBe(true);
    expect(screen.getByText('尚未配置模型')).toBeTruthy();
  });

  it('marks the button busy during a turn', () => {
    renderBar({ value: '续写', submitting: true });
    const send = screen.getByRole('button', { name: '提交中' });
    expect(send.getAttribute('aria-busy')).toBe('true');
    expect(send.hasAttribute('disabled')).toBe(true);
  });

  it('offers an idempotent retry and keeps the uncertain request text read-only', () => {
    const props = renderBar({ value: '保留的原始输入', retryPending: true });
    const box = screen.getByLabelText('创作要求') as HTMLTextAreaElement;
    expect(box.readOnly).toBe(true);
    expect(box.value).toBe('保留的原始输入');
    expect(screen.getByText(/重试时会先核对这条消息/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '核对后重试' }));
    expect(props.onSubmit).toHaveBeenCalledWith('保留的原始输入');
  });

  it('keeps preparation status and cancel wording out of the prompt controls', () => {
    renderBar({
      value: '准备中的输入',
      onStop: vi.fn(),
      stopLabel: '中止',
    });
    expect(screen.queryByText('正在运行')).toBeNull();
    expect(screen.queryByText('取消准备')).toBeNull();
    expect(screen.getByRole('button', { name: '中止当前请求' })).toBeTruthy();
  });

  it('模型只以只读摘要出现，改它要去设置那一格', () => {
    // 之前这里是一个永远点不动的下拉：`models={[]}` 之下它只可能禁用，作者点了什么也发生不了。
    const props = renderBar({ modelSummary: { label: '未配置模型', tone: 'warn' } });
    expect(screen.queryByRole('combobox')).toBeNull();
    expect(screen.getByTestId('model-summary').textContent).toBe('未配置模型');
    fireEvent.click(screen.getByRole('button', { name: '打开模型设置' }));
    expect(props.onOpenSettings).toHaveBeenCalledTimes(1);
  });

  it('shows a skeleton while the model summary is loading', () => {
    renderBar({ modelSummary: { label: '模型配置读取中…', tone: 'neutral', loading: true } });
    const summary = screen.getByTestId('model-summary');
    expect(summary.textContent).toContain('模型配置读取中…');
    expect(summary.querySelector('.animate-pulse')).toBeTruthy();
  });

  it('uses a short model label on narrow screens', () => {
    renderBar({ modelSummary: { label: '未配置模型', tone: 'warn', shortLabel: '未配置' } });
    const summary = screen.getByTestId('model-summary');
    expect(summary.textContent).toContain('未配置');
    expect(summary.querySelector('[class*="sm:hidden"]')?.textContent).toBe('未配置');
  });

  it('模型目录由锚定的非模态 Popover 打开和关闭，期间保留输入草稿', async () => {
    const onOpenModelPicker = vi.fn();
    const onCloseModelPicker = vi.fn();
    const props: PromptBarProps = {
      value: '不要丢掉这句草稿',
      onChange: vi.fn(),
      onSubmit: vi.fn(),
      contexts: [],
      onRemoveContext: vi.fn(),
      modelSummary: { label: 'catalog-model', tone: 'ok' },
      onOpenSettings: vi.fn(),
      onOpenModelPicker,
      onCloseModelPicker,
      modelPickerContent: <p>模型目录内容</p>,
      modelPickerOpen: false,
    };
    const view = render(<PromptBar {...props} />);
    const trigger = screen.getByRole('button', { name: /选择模型，当前模型 catalog-model/ });

    fireEvent.click(trigger);
    expect(onOpenModelPicker).toHaveBeenCalledWith(trigger);
    view.rerender(<PromptBar {...props} modelPickerOpen />);
    const dialog = await screen.findByRole('dialog', { name: '选择模型' }, { timeout: 5000 });
    expect(screen.getByText('模型目录内容')).toBeTruthy();
    expect(screen.getAllByTestId('model-summary')).toHaveLength(1);
    expect((screen.getByLabelText('创作要求') as HTMLTextAreaElement).value).toBe('不要丢掉这句草稿');

    fireEvent.keyDown(dialog, { key: 'Escape' });
    expect(onCloseModelPicker).toHaveBeenCalledTimes(1);
  });

  it('hints @ and / discovery in placeholder, supports drag-drop files, and offers stop-and-send when running with draft', () => {
    const onDropFiles = vi.fn();
    const onStop = vi.fn();
    const onStopAndSend = vi.fn();
    const file = new File(['hello'], 'notes.md', { type: 'text/markdown' });
    renderBar({
      value: '改成先审校再写',
      onStop,
      onStopAndSend,
      onDropFiles,
    });

    const box = screen.getByLabelText('创作要求') as HTMLTextAreaElement;
    expect(box.placeholder).toContain('@');
    expect(box.placeholder).toContain('/');

    const composer = screen.getByTestId('composer');
    fireEvent.drop(composer, { dataTransfer: { files: [file], types: ['Files'] } });
    expect(onDropFiles).toHaveBeenCalledWith([file]);

    fireEvent.click(screen.getByRole('button', { name: '中止并改发' }));
    expect(onStopAndSend).toHaveBeenCalledTimes(1);
    expect(onStop).not.toHaveBeenCalled();
  });

  it('skips disabled leading option for activeIndex, supports Tab/Home/End, and scrolls active option into view', () => {
    const onAutocompleteSelect = vi.fn();
    const scrollIntoView = vi.fn();
    const originalScrollIntoView = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = scrollIntoView;
    try {
      const autocompleteItems: ComposerAutocompleteItem[] = [
        { id: 'disabled-first', label: '禁用首项', disabled: true },
        { id: 'first-enabled', label: '第一可用项' },
        { id: 'second-enabled', label: '第二可用项' },
      ];
      renderBar({
        value: '/',
        autocompleteItems,
        slashAutocompleteItems: autocompleteItems,
        onAutocompleteSelect,
      });
      const box = screen.getByLabelText('创作要求');
      expect(box.getAttribute('aria-activedescendant')).toBe('composer-autocomplete-option-1');
      expect(screen.getByRole('option', { name: '第一可用项' }).getAttribute('aria-selected')).toBe('true');

      fireEvent.keyDown(box, { key: 'End' });
      expect(box.getAttribute('aria-activedescendant')).toBe('composer-autocomplete-option-2');
      expect(scrollIntoView).toHaveBeenCalled();

      fireEvent.keyDown(box, { key: 'Home' });
      expect(box.getAttribute('aria-activedescendant')).toBe('composer-autocomplete-option-1');

      fireEvent.keyDown(box, { key: 'Tab' });
      expect(onAutocompleteSelect).toHaveBeenCalledWith('/', expect.objectContaining({ id: 'first-enabled' }));
    } finally {
      Element.prototype.scrollIntoView = originalScrollIntoView;
    }
  });
});
