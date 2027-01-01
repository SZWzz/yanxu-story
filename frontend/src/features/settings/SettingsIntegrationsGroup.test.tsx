import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { describe, expect, it, vi } from 'vitest';

import { SettingsIntegrationsGroup } from './SettingsIntegrationsGroup';

vi.mock('../../components/licensing/CapabilityNotice', () => ({
  CapabilityGate: ({ children }: { children: ReactNode }) => <>{children}</>,
}));
vi.mock('./WebSearchSettingsPanel', () => ({
  WebSearchSettingsPanel: ({ onDirtyChange }: { onDirtyChange: (dirty: boolean) => void }) => (
    <>
      <button onClick={() => onDirtyChange(true)}>修改搜索</button>
      <button onClick={() => onDirtyChange(false)}>保存搜索</button>
    </>
  ),
}));
vi.mock('../../services/mcpSettings', () => ({
  fetchMcpServers: async () => ({ kind: 'ok', value: { store_revision: 0, servers: [] } }),
  fetchProjectMcpBindings: async (project_id: string) => ({ kind: 'ok', value: { project_id, servers: [] } }),
}));

function tools() {
  fireEvent.click(screen.getByRole('tab', { name: '外部工具（MCP）' }));
}

describe('网页搜索和外部工具的未保存状态', () => {
  it('keeps the hidden tool draft dirty after saving search and discards it only on explicit discard', async () => {
    const report = vi.fn();
    const group = (discardToken: number) => (
      <SettingsIntegrationsGroup projectId="alpha" onDirtyChange={report} discardToken={discardToken} />
    );
    const view = render(group(0));
    tools();
    await screen.findByTestId('mcp-empty');
    fireEvent.click(screen.getByRole('button', { name: '添加服务' }));
    fireEvent.change(screen.getByLabelText('凭据（KEY=value）'), { target: { value: 'TEST=private-value' } });
    await waitFor(() => expect(report).toHaveBeenLastCalledWith(true));
    fireEvent.click(screen.getByRole('tab', { name: '网页搜索' }));
    fireEvent.click(screen.getByText('修改搜索'));
    fireEvent.click(screen.getByText('保存搜索'));
    expect(report).toHaveBeenLastCalledWith(true);
    tools();
    expect(screen.getByDisplayValue('TEST=private-value')).toBeTruthy();
    view.rerender(group(1));
    await screen.findByTestId('mcp-empty');
    expect(screen.queryByDisplayValue('TEST=private-value')).toBeNull();
    expect(report).toHaveBeenLastCalledWith(false);
  });

  it('drops pasted text when the project changes even while the search tab is visible', async () => {
    const report = vi.fn();
    const group = (projectId: string) => <SettingsIntegrationsGroup projectId={projectId} onDirtyChange={report} />;
    const view = render(group('alpha'));
    tools();
    await screen.findByTestId('mcp-empty');
    fireEvent.click(screen.getByRole('button', { name: '粘贴 JSON 导入' }));
    fireEvent.change(screen.getByLabelText('mcpServers JSON'), { target: { value: 'partial private text' } });
    expect(report).toHaveBeenLastCalledWith(true);
    fireEvent.click(screen.getByRole('tab', { name: '网页搜索' }));
    view.rerender(group('beta'));
    tools();
    await screen.findByTestId('mcp-empty');
    expect(screen.queryByDisplayValue('partial private text')).toBeNull();
    expect(report).toHaveBeenLastCalledWith(false);
  });
});
