import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ModelPickerDialog } from './ModelPickerDialog';
import type { ModelSettings } from '../../services/settings';
import { fetchProviderModels } from '../../services/retrieval';

vi.mock('../../services/retrieval', () => ({
  fetchProviderModels: vi.fn(),
}));

const settings: ModelSettings = {
  provider: 'test-provider',
  baseUrl: '',
  model: 'legacy-custom-model',
  timeoutSeconds: 30,
  contextWindow: null,
  contextWindowSource: '',
  reasoningEffort: 'none',
  effectiveReasoningEffort: 'none',
  reasoningEffortFallback: null,
  reasoningEffortOptions: [{ value: 'none', label: '关闭' }],
  hasApiKey: false,
  secretStorage: 'none',
  status: 'ready',
  scope: '__global__',
};

const catalog = {
  status: 'ready',
  provider: 'test-provider',
  models: ['catalog-model', 'second-model'],
  source: 'stub',
  metadataSource: 'stub',
  reasoningEffortOptionsByModel: {
    'catalog-model': [
      { value: 'none', label: '关闭' },
      { value: 'low', label: '低' },
      { value: 'high', label: '高' },
    ],
  },
};

function renderPicker(onApply = vi.fn().mockResolvedValue({ ok: true as const })) {
  const anchor = document.createElement('button');
  document.body.append(anchor);
  const result = render(
    <ModelPickerDialog
      projectId="project-1"
      settings={settings}
      saving={false}
      anchor={anchor}
      onClose={vi.fn()}
      onApply={onApply}
      onEditModels={vi.fn()}
    />,
  );
  return { ...result, anchor, onApply };
}

function renderPickerWith(
  settingsOverride: ModelSettings,
  onApply = vi.fn().mockResolvedValue({ ok: true as const }),
) {
  const anchor = document.createElement('button');
  document.body.append(anchor);
  const result = render(
    <ModelPickerDialog
      projectId="project-1"
      settings={settingsOverride}
      saving={false}
      anchor={anchor}
      onClose={vi.fn()}
      onApply={onApply}
      onEditModels={vi.fn()}
    />,
  );
  return { ...result, anchor, onApply };
}

describe('ModelPickerDialog HeroUI selection semantics', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.mocked(fetchProviderModels).mockResolvedValue({ kind: 'ok', catalog });
  });

  afterEach(() => {
    cleanup();
    document.querySelectorAll('body > button').forEach((button) => button.remove());
  });

  it('keeps a saved custom model in a searchable single-select listbox', async () => {
    renderPicker();

    const list = await screen.findByRole('listbox', { name: '模型' });
    const customModel = screen.getByRole('option', { name: 'legacy-custom-model' });
    expect(list).not.toBeNull();
    expect(customModel.getAttribute('aria-selected')).toBe('true');
    expect(within(list).getAllByRole('option')[0].textContent).toBe('legacy-custom-model');

    const search = screen.getByRole('searchbox', { name: '搜索模型' });
    fireEvent.change(search, { target: { value: 'second' } });
    expect(screen.getByRole('option', { name: 'second-model' })).not.toBeNull();
    expect(screen.queryByRole('option', { name: 'legacy-custom-model' })).toBeNull();
  });

  it('pins the currently selected model to the top of the catalog', async () => {
    renderPickerWith({ ...settings, model: 'second-model' });
    const list = await screen.findByRole('listbox', { name: '模型' });
    expect(within(list).getAllByRole('option').map((option) => option.textContent))
      .toEqual(['second-model', 'catalog-model']);
  });

  it('syncs the selected model and effort when settings change outside the picker', async () => {
    const view = renderPicker();
    await screen.findByRole('listbox', { name: '模型' });
    expect(screen.getByRole('option', { name: 'legacy-custom-model' }).getAttribute('aria-selected')).toBe('true');

    view.rerender(
      <ModelPickerDialog
        projectId="project-1"
        settings={{ ...settings, model: 'catalog-model', reasoningEffort: 'high', effectiveReasoningEffort: 'high' }}
        saving={false}
        anchor={view.anchor}
        onClose={vi.fn()}
        onApply={view.onApply}
        onEditModels={vi.fn()}
      />,
    );
    await waitFor(() => expect(
      screen.getByRole('option', { name: 'catalog-model' }).getAttribute('aria-selected'),
    ).toBe('true'));
  });

  it('exposes thinking as a switch and reasoning strength as a radio group', async () => {
    const onApply = vi.fn().mockResolvedValue({ ok: true as const });
    renderPicker(onApply);

    const model = await screen.findByRole('option', { name: 'catalog-model' });
    fireEvent.pointerEnter(model);
    const toggle = await screen.findByRole('switch', { name: '思考开关' });
    expect((toggle as HTMLInputElement).checked).toBe(false);
    expect(screen.getByRole('radiogroup', { name: '推理强度' })).not.toBeNull();
    fireEvent.click(screen.getByRole('radio', { name: '低' }));
    expect(onApply).not.toHaveBeenCalled();

    fireEvent.click(toggle);
    await waitFor(() => expect(onApply).toHaveBeenCalledWith('catalog-model', 'low'));
    fireEvent.click(screen.getByRole('radio', { name: '高' }));
    await waitFor(() => expect(onApply).toHaveBeenLastCalledWith('catalog-model', 'high'));
  });

  it('自动或程序化焦点不打开二级设置，明确的键盘导航才打开', async () => {
    renderPicker();
    const model = await screen.findByRole('option', { name: 'catalog-model' });
    fireEvent.focus(model);
    expect(screen.queryByRole('region', { name: 'catalog-model 的思考设置' })).toBeNull();
    fireEvent.keyDown(model, { key: 'ArrowRight' });
    expect(await screen.findByRole('region', { name: 'catalog-model 的思考设置' })).toBeTruthy();
  });

  it('鼠标离开具体模型回到搜索时收起二级设置，悬停不更改模型', async () => {
    const { onApply } = renderPicker();
    const model = await screen.findByRole('option', { name: 'catalog-model' });
    const search = screen.getByRole('searchbox', { name: '搜索模型' });
    search.focus();
    fireEvent.pointerEnter(model);
    expect(await screen.findByRole('region', { name: 'catalog-model 的思考设置' })).toBeTruthy();
    fireEvent.pointerLeave(model);
    fireEvent.pointerEnter(search);
    await waitFor(() => expect(screen.queryByRole('region', { name: 'catalog-model 的思考设置' })).toBeNull());
    expect(onApply).not.toHaveBeenCalled();
  });

  it('触屏经过不误展开，点按当前模型后手指离开也保持设置', async () => {
    renderPicker();
    const model = await screen.findByRole('option', { name: 'legacy-custom-model' });
    // jsdom has no native PointerEvent; preserve the real pointer type explicitly.
    fireEvent(model, Object.assign(new Event('pointerover', { bubbles: true }), { pointerType: 'touch' }));
    expect(screen.queryByRole('region', { name: 'legacy-custom-model 的思考设置' })).toBeNull();
    fireEvent(model, Object.assign(new Event('pointerdown', { bubbles: true }), { pointerType: 'touch' }));
    fireEvent(model, Object.assign(new Event('pointerup', { bubbles: true }), { pointerType: 'touch' }));
    expect(screen.getByRole('region', { name: 'legacy-custom-model 的思考设置' })).toBeTruthy();
    fireEvent(model, Object.assign(new Event('pointerout', { bubbles: true }), { pointerType: 'touch' }));
    await new Promise(resolve => setTimeout(resolve, 240));
    expect(screen.getByRole('region', { name: 'legacy-custom-model 的思考设置' })).toBeTruthy();
  });
});
