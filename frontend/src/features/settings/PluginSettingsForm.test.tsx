import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchPluginSettings, savePluginSettings } from '../../services/plugins';
import { PluginSettingsForm } from './PluginSettingsForm';

vi.mock('../../services/plugins', () => ({
  fetchPluginSettings: vi.fn(),
  savePluginSettings: vi.fn(),
}));

const schema = { properties: {
  show: { type: 'boolean', title: '显示注释', default: true },
  label: { type: 'string', title: '注释标题' },
  limit: { type: 'integer', title: '上限', minimum: 1 },
  copies: { type: 'integer', title: '份数', enum: [1, 2, 3] },
} };
const stored = { show: false, label: '旁注', limit: 20, copies: 2, extra: { layout: 'wide' } };
function form(options: Partial<Parameters<typeof PluginSettingsForm>[0]> = {}) {
  return <PluginSettingsForm pluginId="notes" pluginName="笔记" schema={schema} {...options} />;
}

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(fetchPluginSettings).mockResolvedValue({ kind: 'ok', values: stored, schema });
  vi.mocked(savePluginSettings).mockImplementation(async (_, values) => ({ kind: 'ok', values, schema }));
});

describe('插件设置的读取和保存', () => {
  it('shows a read retry without exposing a blank editable document', async () => {
    vi.mocked(fetchPluginSettings).mockResolvedValueOnce({ kind: 'failed', detail: 'network' });
    render(form());
    await screen.findByRole('alert');
    expect(screen.queryByLabelText('注释标题')).toBeNull();
    const save = screen.queryByRole('button', { name: '保存' }) as HTMLButtonElement | null;
    expect(!save || save.disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: '重新读取插件设置' }));
    expect(await screen.findByDisplayValue('旁注')).toBeTruthy();
    expect(savePluginSettings).not.toHaveBeenCalled();
  });

  it('allows an unfinished number and never truncates a decimal to save an integer', async () => {
    render(form());
    const input = await screen.findByLabelText('上限') as HTMLInputElement;
    for (const value of ['', '1.5', '-2']) {
      fireEvent.change(input, { target: { value } });
      expect(input.value).toEqual(value);
      fireEvent.click(screen.getByRole('button', { name: '保存' }));
      expect(savePluginSettings).not.toHaveBeenCalled();
      expect(screen.getByRole('alert').textContent).toContain('上限');
    }
    fireEvent.change(input, { target: { value: '12' } });
    fireEvent.change(screen.getByLabelText('份数'), { target: { value: '3' } });
    fireEvent.click(screen.getByRole('button', { name: '保存' }));
    await screen.findByText('已保存');
    expect(savePluginSettings).toHaveBeenCalledWith('notes', { ...stored, limit: 12, copies: 3 });
  });

  it('never auto-saves an unrelated text edit on a mixed form', async () => {
    render(form({ autoSave: true }));
    fireEvent.change(await screen.findByLabelText('注释标题'), { target: { value: '尚未改完' } });
    fireEvent.click(screen.getByRole('switch', { name: '显示注释' }));
    expect(savePluginSettings).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '保存' }));
    await screen.findByText('已保存');
    expect(savePluginSettings).toHaveBeenCalledWith('notes', { ...stored, show: true, label: '尚未改完' });
  });

  it('keeps immediate saves for switch-only forms and rolls a rejection back to the saved value', async () => {
    vi.mocked(savePluginSettings).mockResolvedValueOnce({ kind: 'failed', detail: '设置不合法' });
    render(form({ autoSave: true, schema: { properties: { show: schema.properties.show } } }));
    const toggle = await screen.findByRole('switch', { name: '显示注释' });
    fireEvent.click(toggle);
    await screen.findByRole('alert');
    expect(savePluginSettings).toHaveBeenCalledTimes(1);
    expect(toggle.getAttribute('aria-checked')).toBe('false');
  });

  it('locks writes on a lost reply, allows readback and only clears edits after reloading', async () => {
    const dirty = vi.fn();
    vi.mocked(savePluginSettings).mockResolvedValueOnce({ kind: 'unknown' });
    render(form({ onDirtyChange: dirty }));
    fireEvent.change(await screen.findByLabelText('注释标题'), { target: { value: '新标题' } });
    await waitFor(() => expect(dirty).toHaveBeenLastCalledWith(true));
    fireEvent.click(screen.getByRole('button', { name: '保存' }));
    expect((await screen.findByRole('alert')).textContent).toContain('未确认');
    expect(screen.getByDisplayValue('新标题')).toBeTruthy();
    expect(dirty).toHaveBeenLastCalledWith(true);
    const save = screen.queryByRole('button', { name: '保存' }) as HTMLButtonElement | null;
    expect(!save || save.disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: '重新读取插件设置' }));
    await screen.findByDisplayValue('旁注');
    await waitFor(() => expect(dirty).toHaveBeenLastCalledWith(false));
    expect(savePluginSettings).toHaveBeenCalledTimes(1);
  });

  it('warns before closing a draft and clears it on an explicit discard', async () => {
    const onClose = vi.fn();
    const view = render(form({ discardToken: 1, onClose }));
    fireEvent.change(await screen.findByLabelText('注释标题'), { target: { value: '新标题' } });
    fireEvent.click(screen.getByRole('button', { name: '收起' }));
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '继续编辑' }));
    expect(screen.getByDisplayValue('新标题')).toBeTruthy();
    view.rerender(form({ discardToken: 2, onClose }));
    await screen.findByDisplayValue('旁注');
    fireEvent.click(screen.getByRole('button', { name: '收起' }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
