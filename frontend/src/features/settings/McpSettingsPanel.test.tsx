import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  deleteMcpServer,
  discoverMcpServer,
  fetchMcpServers,
  fetchMcpStatus,
  fetchProjectMcpBindings,
  saveMcpServer,
  saveProjectMcpBinding,
  type McpServerSummary,
} from '../../services/mcpSettings';
import { McpSettingsPanel } from './McpSettingsPanel';

vi.mock('../../services/mcpSettings', () => ({
  fetchMcpServers: vi.fn(),
  fetchMcpStatus: vi.fn(),
  fetchProjectMcpBindings: vi.fn(),
  saveMcpServer: vi.fn(),
  deleteMcpServer: vi.fn(),
  discoverMcpServer: vi.fn(),
  saveProjectMcpBinding: vi.fn(),
}));

const server: McpServerSummary = {
  server_id: 'demo',
  display_name: 'Demo',
  transport: 'stdio',
  protocol: '2025-11-25',
  enabled: true,
  revision: 1,
  store_revision: 1,
  command: 'python3',
  args: ['server.py'],
  cwd: null,
  env: {},
  secret_env: ['DEMO_TOKEN'],
  inherit_default_environment: true,
  url: null,
  secret_headers: [],
  allow_loopback_http: false,
  limits: {},
  secret_present: { DEMO_TOKEN: true },
};

const idleStatus = {
  server_id: 'demo',
  state: 'idle' as const,
  reason: 'configured and enabled; no connection is held by this runtime',
  sdk_available: true,
  last_error: '',
  install_hint: '',
  connection_generation: null,
  runtime_generation: 1,
  secret_present: { DEMO_TOKEN: true },
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchMcpServers).mockResolvedValue({
    kind: 'ok',
    value: { store_revision: 1, servers: [server] },
  });
  vi.mocked(fetchMcpStatus).mockResolvedValue({ kind: 'ok', value: idleStatus });
  vi.mocked(fetchProjectMcpBindings).mockResolvedValue({
    kind: 'ok',
    value: { project_id: 'alpha', servers: [] },
  });
  vi.mocked(saveMcpServer).mockResolvedValue({ kind: 'ok', value: server });
  vi.mocked(deleteMcpServer).mockResolvedValue({ kind: 'ok', value: { server_id: 'demo', revoked_grants: 0 } });
  vi.mocked(discoverMcpServer).mockResolvedValue({
    kind: 'ok',
    value: {
      server_id: 'demo',
      transport: 'stdio',
      protocol: '2025-11-25',
      complete: true,
      pages_read: 1,
      duration_seconds: 0.2,
      tools: [
        { name: 'echo', description: 'Echo the text', schema_ok: true, schema_error: '' },
        { name: 'bump', description: 'Increment a counter', schema_ok: true, schema_error: '' },
        { name: 'read_counter', description: 'Read a counter (verification)', schema_ok: true, schema_error: '' },
      ],
      excluded: [],
    },
  });
  vi.mocked(saveProjectMcpBinding).mockResolvedValue({ kind: 'ok', value: [] });
});

describe('McpSettingsPanel', () => {
  it('keeps unfinished lines, spaces, and repeated keystrokes until save, and reports unsaved changes', async () => {
    const dirty = vi.fn();
    render(<McpSettingsPanel projectId="alpha" onDirtyChange={dirty} />);
    await screen.findByText('Demo');
    fireEvent.click(screen.getByRole('button', { name: '添加服务' }));
    const env = screen.getByLabelText('普通环境变量（KEY=value）') as HTMLTextAreaElement;
    const args = screen.getByLabelText('参数（每行一个）') as HTMLTextAreaElement;
    const keys = screen.getByLabelText('存放凭据的环境变量名（每行一个）') as HTMLTextAreaElement;
    for (const [element, value] of [[env, 'FO'], [env, 'FOO=ab=c\n'], [args, 'first value\n'], [keys, 'SECRET_A\n']] as const) {
      fireEvent.change(element, { target: { value } });
      expect(element.value).toBe(value);
    }
    expect(dirty).toHaveBeenLastCalledWith(true);
    expect(screen.getByRole('button', { name: '编辑' }).hasAttribute('disabled')).toBe(true);
    fireEvent.change(args, { target: { value: 'first value\n--next\n' } });
    fireEvent.change(screen.getByLabelText('服务 ID'), { target: { value: 'demo-two' } });
    fireEvent.change(screen.getByLabelText('可执行程序'), { target: { value: 'python' } });
    fireEvent.click(screen.getByRole('button', { name: '保存设置' }));
    await waitFor(() => expect(saveMcpServer).toHaveBeenCalledTimes(1));
    expect(vi.mocked(saveMcpServer).mock.calls[0][0]).toMatchObject({
      env: { FOO: 'ab=c' }, args: ['first value', '--next'], secret_env: ['SECRET_A'],
    });
    await waitFor(() => expect(dirty).toHaveBeenLastCalledWith(false));
  });

  it('retains the saved arguments and space-sensitive values when only renaming a service', async () => {
    const stored = { ...server, args: ['--code', 'print(1)\nprint(2)', ''], env: { TITLE: ' a ', TEXT: 'a\nb' } };
    vi.mocked(fetchMcpServers).mockResolvedValueOnce({ kind: 'ok', value: { store_revision: 1, servers: [stored] } });
    render(<McpSettingsPanel projectId="alpha" />);
    fireEvent.click(await screen.findByRole('button', { name: '编辑' }));
    fireEvent.change(screen.getByLabelText('显示名'), { target: { value: '新名字' } });
    fireEvent.click(screen.getByRole('button', { name: '保存设置' }));
    await waitFor(() => expect(saveMcpServer).toHaveBeenCalledTimes(1));
    expect(vi.mocked(saveMcpServer).mock.calls[0][0]).toMatchObject({ args: stored.args, env: stored.env });
  });

  it.each(['缺少等号', 'KEY=one\nKEY=two', 'KEY=  '])('does not drop or echo malformed credential lines %s', async value => {
    render(<McpSettingsPanel projectId="alpha" />);
    fireEvent.click(await screen.findByRole('button', { name: '编辑' }));
    fireEvent.change(screen.getByLabelText('凭据（KEY=value）'), { target: { value } });
    fireEvent.click(screen.getByRole('button', { name: '保存设置' }));
    expect(saveMcpServer).not.toHaveBeenCalled();
    const notice = await screen.findByRole('alert');
    expect(notice.textContent).toContain('凭据');
    expect(notice.textContent).not.toContain(value);
  });

  it('does not send a setting twice after a lost reply and only reads when checking', async () => {
    vi.mocked(saveMcpServer).mockResolvedValueOnce({ kind: 'unknown', detail: '中断' });
    render(<McpSettingsPanel projectId="alpha" />);
    fireEvent.click(await screen.findByRole('button', { name: '编辑' }));
    fireEvent.change(screen.getByLabelText('显示名'), { target: { value: '新名字' } });
    const save = screen.getByRole('button', { name: '保存设置' });
    fireEvent.click(save);
    expect((await screen.findByRole('alert')).textContent).toContain('未确认');
    expect(save.hasAttribute('disabled')).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: '重新读取设置' }));
    await waitFor(() => expect(fetchMcpServers).toHaveBeenCalledTimes(2));
    expect(saveMcpServer).toHaveBeenCalledTimes(1);
    expect(discoverMcpServer).not.toHaveBeenCalled();
  });

  it('does not show an empty list or ungranted tools when either read fails', async () => {
    vi.mocked(fetchMcpServers).mockResolvedValueOnce({ kind: 'failed', detail: 'network' });
    render(<McpSettingsPanel projectId="alpha" />);
    await screen.findByRole('alert');
    expect(screen.queryByTestId('mcp-empty')).toBeNull();
    vi.mocked(fetchProjectMcpBindings).mockResolvedValueOnce({ kind: 'failed', detail: 'network' });
    fireEvent.click(screen.getByRole('button', { name: '重新读取设置' }));
    await screen.findByText('Demo');
    await waitFor(() => expect(screen.getByText(/授权状态未确认/)).toBeTruthy());
    expect(screen.queryByText(/项目授权：未授权/)).toBeNull();
    const fetch = screen.getByRole('button', { name: '获取工具列表' });
    expect(fetch.hasAttribute('disabled')).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: '重新读取设置' }));
    await waitFor(() => expect(fetch.hasAttribute('disabled')).toBe(false));
  });

  it('preserves complex verification, proposal effects and per-tool policy when a different tool is selected', async () => {
    const dirty = vi.fn();
    const existing = {
      remote_name: 'bump', effects: ['propose' as const], execution_mode: 'sequential' as const, policy_revision: 'v8',
      verification: {
        remote_name: 'read_counter', arguments: { id: { from_argument: 'key' }, type: { literal: '本地' } },
        applied_when: { field: 'done', equals: true },
      },
    };
    const grant = { server_id: 'demo', enabled: true, policy_revision: 'v4', revision: 7, updated_at: '', bindings: [existing] };
    vi.mocked(fetchProjectMcpBindings).mockResolvedValueOnce({ kind: 'ok', value: { project_id: 'alpha', servers: [grant] } });
    render(<McpSettingsPanel projectId="alpha" onDirtyChange={dirty} />);
    await screen.findByText(/已启用 · 1 个工具/);
    fireEvent.click(screen.getByRole('button', { name: '获取工具列表' }));
    await screen.findByText('工具目录：demo');
    expect(screen.getByText(/保留.*高级核对规则/)).toBeTruthy();
    fireEvent.click(screen.getByRole('switch', { name: 'echo' }));
    expect(dirty).toHaveBeenLastCalledWith(true);
    fireEvent.click(screen.getByRole('button', { name: '保存项目授权' }));
    const [project, saved] = vi.mocked(saveProjectMcpBinding).mock.calls[0];
    expect(project).toBe('alpha');
    expect(saved.policy_revision).toBe('v4');
    expect(saved.expected_revision).toBe(7);
    expect(saved.bindings.find(item => item.remote_name === 'bump')).toEqual(existing);
  });

  it('shows and preserves old grants absent from the directory until explicitly removed', async () => {
    const existing = {
      remote_name: 'previous_tool', effects: ['read' as const], execution_mode: 'parallel' as const, policy_revision: 'v8',
    };
    const grant = { server_id: 'demo', enabled: true, policy_revision: 'v8', revision: 1, updated_at: '', bindings: [existing] };
    vi.mocked(fetchProjectMcpBindings).mockResolvedValueOnce({ kind: 'ok', value: { project_id: 'alpha', servers: [grant] } });
    render(<McpSettingsPanel projectId="alpha" />);
    fireEvent.click(await screen.findByRole('button', { name: '获取工具列表' }));
    await screen.findByText('工具目录：demo');
    expect(screen.getByText(/本次目录未列出/)).toBeTruthy();
    expect((screen.getByRole('switch', { name: 'previous_tool' }) as HTMLInputElement).checked).toBe(true);
    fireEvent.click(screen.getByRole('switch', { name: 'echo' }));
    fireEvent.click(screen.getByRole('button', { name: '保存项目授权' }));
    await waitFor(() => expect(saveProjectMcpBinding).toHaveBeenCalledOnce());
    expect(vi.mocked(saveProjectMcpBinding).mock.calls[0][1].bindings).toContainEqual(existing);
  });

  it('does not silently truncate or select one of several JSON services', async () => {
    render(<McpSettingsPanel projectId="alpha" />);
    await screen.findByText('Demo');
    fireEvent.click(screen.getByRole('button', { name: '粘贴 JSON 导入' }));
    const json = screen.getByLabelText('mcpServers JSON');
    for (const mcpServers of [
      { one: { command: 'a' }, two: { command: 'b' } }, { ['a'.repeat(65)]: { command: 'c' } },
      { one: { command: 'test', args: [{ key: 'value' }] } },
    ]) {
      const value = JSON.stringify({ mcpServers });
      fireEvent.change(json, { target: { value } });
      fireEvent.click(screen.getByRole('button', { name: '填入设置' }));
      expect(screen.getByRole('alert')).toBeTruthy();
      expect(screen.getByDisplayValue(value)).toBeTruthy();
      expect(screen.queryByLabelText('服务 ID')).toBeNull();
    }
    expect(saveMcpServer).not.toHaveBeenCalled();
  });

  it.each([
    { config: { command: 'python', env: { MODE: 'test', SERVICE_API_KEY: 'demo-key' } }, key: 'SERVICE_API_KEY' },
    { config: { url: 'https://example.test/', headers: { Authorization: 'demo-key' } }, key: 'Authorization' },
  ])('separates $key from ordinary values for review before importing', async ({ config, key }) => {
    render(<McpSettingsPanel projectId="alpha" />);
    await screen.findByText('Demo');
    fireEvent.click(screen.getByRole('button', { name: '粘贴 JSON 导入' }));
    fireEvent.change(screen.getByLabelText('mcpServers JSON'), {
      target: { value: JSON.stringify({ mcpServers: { test: config } }) },
    });
    fireEvent.click(screen.getByRole('button', { name: '填入设置' }));
    const secrets = screen.getByLabelText('凭据（KEY=value）') as HTMLTextAreaElement;
    expect(secrets.value).toBe(key + '=demo-key');
    expect(screen.getByDisplayValue(key)).toBeTruthy();
    expect(screen.queryByDisplayValue(/MODE=test.*demo-key/s)).toBeNull();
    expect(saveMcpServer).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '保存设置' }));
    const { secrets: saved, ...rest } = vi.mocked(saveMcpServer).mock.calls[0][0];
    expect(saved).toEqual({ [key]: 'demo-key' });
    expect(JSON.stringify(rest)).not.toContain('demo-key');
  });

  it('drops stale connection status when refresh fails', async () => {
    vi.mocked(fetchMcpStatus).mockResolvedValueOnce({ kind: 'ok', value: { ...idleStatus, state: 'live' } });
    vi.mocked(fetchMcpStatus).mockResolvedValueOnce({ kind: 'failed', detail: 'read failed' });
    render(<McpSettingsPanel projectId="alpha" />);
    await screen.findByText('已连接');
    fireEvent.click(screen.getByRole('button', { name: '获取工具列表' }));
    await screen.findByText('工具目录：demo');
    await waitFor(() => expect(screen.getByTestId('mcp-state-demo').textContent).toBe('状态未知'));
  });

  it('handles a legal server named constructor without showing a phantom grant', async () => {
    vi.mocked(fetchMcpServers).mockResolvedValueOnce({
      kind: 'ok', value: { store_revision: 1, servers: [{ ...server, server_id: 'constructor' }] },
    });
    render(<McpSettingsPanel projectId="alpha" />);
    expect(await screen.findByText(/项目授权：未授权/)).toBeTruthy();
  });

  it('lists configured servers with their state and saved secrets (never the values)', async () => {
    render(<McpSettingsPanel projectId="alpha" />);

    expect(await screen.findByText('Demo')).toBeTruthy();
    expect(screen.getByTestId('mcp-state-demo').textContent).toBe('已配置');
    expect(screen.getByText(/点击「获取工具列表」连接服务/)).toBeTruthy();
    expect(screen.queryByText(/no connection is held/)).toBeNull();
    expect(screen.getByText('1 项凭据已保存')).toBeTruthy();
    expect(screen.queryByText(/DEMO_TOKEN=/)).toBeNull();
  });

  it('reports a missing SDK with an install hint instead of pretending to be ready', async () => {
    vi.mocked(fetchMcpStatus).mockResolvedValue({
      kind: 'ok',
      value: {
        ...idleStatus,
        state: 'dependency_missing',
        sdk_available: false,
        reason: 'the optional MCP SDK is not installed in this deployment',
        install_hint: "pip install 'yanxu-harness[mcp]'",
      },
    });
    render(<McpSettingsPanel projectId="alpha" />);

    const notice = await screen.findByTestId('mcp-dependency-missing');
    expect(notice.textContent).toContain("pip install 'yanxu-harness[mcp]'");
    expect(screen.getByTestId('mcp-state-demo').textContent).toBe('未安装 MCP 组件');
  });

  it('saves configuration without running discovery or any business tool', async () => {
    render(<McpSettingsPanel projectId="alpha" />);
    await screen.findByText('Demo');

    fireEvent.click(screen.getByRole('button', { name: '添加服务' }));
    const idField = await screen.findByLabelText('服务 ID');
    fireEvent.change(idField, { target: { value: 'files' } });
    const command = screen.getByLabelText('可执行程序');
    fireEvent.change(command, { target: { value: 'python3' } });
    fireEvent.click(screen.getByRole('button', { name: '保存设置' }));

    await waitFor(() => expect(saveMcpServer).toHaveBeenCalledTimes(1));
    expect(discoverMcpServer).not.toHaveBeenCalled();
    expect(vi.mocked(saveMcpServer).mock.calls[0][0]).toMatchObject({
      server_id: 'files',
      transport: 'stdio',
      command: 'python3',
    });
  });

  it('keeps secret values write-only and sends them only inside the save request', async () => {
    render(<McpSettingsPanel projectId="alpha" />);
    await screen.findByText('Demo');

    fireEvent.click(screen.getByRole('button', { name: '添加服务' }));
    fireEvent.change(await screen.findByLabelText('服务 ID'), { target: { value: 'files' } });
    fireEvent.change(screen.getByLabelText('可执行程序'), { target: { value: 'python3' } });
    fireEvent.change(screen.getByLabelText('凭据（KEY=value）'), { target: { value: 'DEMO_TOKEN=secret-value' } });
    fireEvent.click(screen.getByRole('button', { name: '保存设置' }));

    await waitFor(() => expect(saveMcpServer).toHaveBeenCalledTimes(1));
    expect(vi.mocked(saveMcpServer).mock.calls[0][0].secrets).toEqual({
      DEMO_TOKEN: 'secret-value',
    });
  });

  it('discovers only on the explicit action and saves explicit effects for the project', async () => {
    render(<McpSettingsPanel projectId="alpha" />);
    await screen.findByText('Demo');

    expect(discoverMcpServer).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '获取工具列表' }));

    expect(await screen.findByText('工具目录：demo')).toBeTruthy();
    expect(discoverMcpServer).toHaveBeenCalledTimes(1);
    expect(discoverMcpServer).toHaveBeenCalledWith('demo');

    const bumpSwitch = screen.getByRole('switch', { name: 'bump' });
    fireEvent.click(bumpSwitch);
    const effectSelects = screen.getAllByLabelText('操作权限');
    fireEvent.click(effectSelects[1]);
    fireEvent.click(await screen.findByRole('option', { name: '可能更改数据或对外操作（每次需确认）' }));
    fireEvent.click(screen.getByRole('button', { name: '保存项目授权' }));

    await waitFor(() => expect(saveProjectMcpBinding).toHaveBeenCalledTimes(1));
    const [, payload] = vi.mocked(saveProjectMcpBinding).mock.calls[0];
    expect(payload.server_id).toBe('demo');
    expect(payload.expected_revision).toBe(0);
    expect(payload.bindings).toEqual([
      {
        remote_name: 'bump',
        effects: ['write'],
        execution_mode: 'sequential',
        policy_revision: '1',
      },
    ]);
  });

  it('shows the bounded failure reason for a failed or stale server', async () => {
    vi.mocked(fetchMcpStatus).mockResolvedValue({
      kind: 'ok',
      value: {
        ...idleStatus,
        state: 'stale',
        reason: 'the last catalog read did not complete; run discovery again',
        last_error: 'McpProtocolError: the tool directory repeated a pagination cursor',
      },
    });
    render(<McpSettingsPanel projectId="alpha" />);

    expect(await screen.findByText('工具列表已过期')).toBeTruthy();
    expect(screen.getByText(/工具列表未能完整加载/)).toBeTruthy();
    const reason = screen.getByText('McpProtocolError: the tool directory repeated a pagination cursor');
    expect(reason.closest('details')?.open).toBe(false);
  });

  it('deletes a server only after inline confirmation and reports revoked grants', async () => {
    vi.mocked(deleteMcpServer).mockResolvedValue({ kind: 'ok', value: { server_id: 'demo', revoked_grants: 2 } });
    render(<McpSettingsPanel projectId="alpha" />);
    await screen.findByText('Demo');

    fireEvent.click(screen.getByRole('button', { name: '删除' }));
    expect(deleteMcpServer).not.toHaveBeenCalled();
    expect(screen.getByText(/确定删除外部服务「Demo」吗/)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '取消删除' }));
    expect(deleteMcpServer).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: '删除' }));
    fireEvent.click(screen.getByRole('button', { name: '确认删除' }));

    await waitFor(() => expect(deleteMcpServer).toHaveBeenCalledWith('demo', 1));
    expect(await screen.findByTestId('mcp-settings-notice')).toBeTruthy();
    expect(screen.getByTestId('mcp-settings-notice').textContent).toContain('2 个项目授权已撤销');
  });

  it('hides pip install hint in desktop shell and imports mcpServers JSON config', async () => {
    const previousDesktop = window.yanxuDesktop;
    window.yanxuDesktop = { isDesktop: true } as typeof window.yanxuDesktop;
    vi.mocked(fetchMcpStatus).mockResolvedValue({
      kind: 'ok',
      value: {
        ...idleStatus,
        state: 'dependency_missing',
        sdk_available: false,
        reason: 'the optional MCP SDK is not installed in this deployment',
        install_hint: "pip install 'yanxu-harness[mcp]'",
      },
    });
    try {
      render(<McpSettingsPanel projectId="alpha" />);
      const notice = await screen.findByTestId('mcp-dependency-missing');
      expect(notice.textContent).not.toContain('pip install');

      fireEvent.click(screen.getByRole('button', { name: '粘贴 JSON 导入' }));
      fireEvent.change(screen.getByLabelText('mcpServers JSON'), {
        target: {
          value: JSON.stringify({
            mcpServers: {
              notes: { command: 'npx', args: ['-y', '@modelcontextprotocol/server-filesystem', '/tmp'] },
            },
          }),
        },
      });
      fireEvent.click(screen.getByRole('button', { name: '填入设置' }));
      expect((await screen.findByLabelText('服务 ID') as HTMLInputElement).value).toBe('notes');
      expect((screen.getByLabelText('可执行程序') as HTMLInputElement).value).toBe('npx');
    } finally {
      if (previousDesktop === undefined) delete window.yanxuDesktop;
      else window.yanxuDesktop = previousDesktop;
    }
  });
});

describe('McpSettingsPanel 核对配方（外部 unknown 的唯一出口）', () => {
  it('写工具可以声明核对用的只读工具与判定规则，并随绑定一起保存', async () => {
    render(<McpSettingsPanel projectId="alpha" />);
    await screen.findByText('Demo');
    fireEvent.click(screen.getByRole('button', { name: '获取工具列表' }));
    await screen.findByText('工具目录：demo');

    // 打开 bump 的绑定并把效果改成「有副作用」。
    const bumpSwitch = screen.getByRole('switch', { name: 'bump' });
    await waitFor(() => expect((bumpSwitch as HTMLInputElement).disabled).toBe(false));
    fireEvent.click(bumpSwitch);
    const effectSelects = screen.getAllByLabelText('操作权限');
    fireEvent.click(effectSelects[1]);
    fireEvent.click(await screen.findByRole('option', { name: '可能更改数据或对外操作（每次需确认）' }));

    // 配方：用 read_counter 核对，把原调用的 key 传过去，count ≥ 1 视为落地。
    const verifySelect = await screen.findByLabelText('核对用的只读工具');
    fireEvent.click(verifySelect);
    fireEvent.click(await screen.findByRole('option', { name: 'read_counter' }));
    fireEvent.change(screen.getByLabelText('原操作中要核对的参数名'), { target: { value: 'key' } });
    fireEvent.change(screen.getByLabelText('核对结果中的字段名（留空则核对整个结果）'), { target: { value: 'count' } });
    fireEvent.change(screen.getByLabelText('至少达到（数值）'), { target: { value: '1' } });

    fireEvent.click(screen.getByRole('button', { name: '保存项目授权' }));

    await waitFor(() => expect(saveProjectMcpBinding).toHaveBeenCalledTimes(1));
    const [, payload] = vi.mocked(saveProjectMcpBinding).mock.calls[0];
    const bump = payload.bindings.find((item) => item.remote_name === 'bump');
    expect(bump?.verification).toEqual({
      remote_name: 'read_counter',
      arguments: { key: '$key' },
      applied_when: { field: 'count', at_least: 1 },
    });
  });

  it('读工具不出现核对配方，避免把只读绑定写成需要审批的写', async () => {
    render(<McpSettingsPanel projectId="alpha" />);
    await screen.findByText('Demo');
    fireEvent.click(screen.getByRole('button', { name: '获取工具列表' }));
    await screen.findByText('工具目录：demo');
    fireEvent.click(screen.getByRole('switch', { name: 'echo' }));

    expect(screen.queryByLabelText('核对用的只读工具')).toBeNull();
  });
});
