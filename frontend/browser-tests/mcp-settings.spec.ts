/**
 * YMC06：设置页「外部工具（MCP）」的作者闭环。
 *
 * 用自己的后端与自己的 MCP 配置目录（`STORYIDE_MCP_CONFIG_FILE`），所以不会碰到作者本机的
 * 服务清单或凭据。远端是真进程（`tests/mcp_host/fixtures/demo_mcp_server.py`），但**不调用**
 * 任何业务工具：这一条只验证配置 → 显式发现 → 项目绑定的界面闭环。
 */

import { createServer } from 'node:net';
import { mkdtempSync, readFileSync, existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';

import { startIsolatedBackend } from './isolatedBackend';
import { backendPython } from './pythonCommand';

const repoRoot = join(process.cwd(), '..');
const demoServer = join(repoRoot, 'tests/mcp_host/fixtures/demo_mcp_server.py');

async function freePort(): Promise<number> {
  const server = createServer();
  await new Promise<void>((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  const address = server.address();
  if (!address || typeof address === 'string') throw new Error('failed to acquire a free port');
  const port = address.port;
  await new Promise<void>((resolve, reject) => server.close((error) => (error ? reject(error) : resolve())));
  return port;
}

async function openSettings(page: Page) {
  await page.getByTestId('app-nav-rail').getByRole('button', { name: '设置', exact: true }).click();
  await page.getByRole('navigation', { name: '设置分组' }).getByRole('button', { name: '网页搜索与外部工具', exact: true }).click();
  await page.getByRole('tab', { name: '外部工具（MCP）', exact: true }).click();
  const section = page.getByRole('region', { name: '外部工具（MCP）' });
  await expect(section).toBeVisible();
  return section;
}

test.setTimeout(120_000);

test('the author can configure, discover and bind an external MCP server with no business tool running', async ({ page }) => {
  const workspace = mkdtempSync(join(tmpdir(), 'storyide-mcp-'));
  const stateDir = join(workspace, 'state');
  const configFile = join(workspace, 'agent', 'mcp-servers.json');
  const secretsFile = join(workspace, 'agent', 'mcp-secrets.json');
  const backend = await startIsolatedBackend(await freePort(), {
    STORYIDE_MCP_CONFIG_FILE: configFile,
    STORYIDE_MCP_SECRETS_FILE: secretsFile,
  });
  try {
    const projects = await (await backend.api.get('/api/story/projects')).json();
    const projectId = String(projects.projects?.[0]?.id ?? projects[0]?.id ?? 'default');

    await page.goto(backend.origin);
    const section = await openSettings(page);
    await expect(section.getByTestId('mcp-empty')).toBeVisible();

    await section.getByRole('button', { name: '添加服务' }).click();
    await section.getByLabel('服务 ID').fill('demo');
    await section.getByLabel('显示名').fill('演示服务');
    await section.getByLabel('可执行程序').fill(backendPython(repoRoot));
    await page.setViewportSize({ width: 320, height: 640 });
    const args = section.getByLabel('参数（每行一个）');
    await args.fill(demoServer);
    await args.press('End');
    await args.press('Enter');
    await args.pressSequentially('--stdio');
    const env = section.getByLabel('普通环境变量（KEY=value）');
    await env.pressSequentially('DEMO_STATE=');
    await page.keyboard.insertText(stateDir);
    await expect(args).toHaveValue(`${demoServer}\n--stdio`);
    await expect(env).toHaveValue(`DEMO_STATE=${stateDir}`);
    await expect(page.getByText('有未保存的修改')).toBeVisible();
    await page.getByRole('tab', { name: '网页搜索', exact: true }).click();
    await page.getByRole('tab', { name: '外部工具（MCP）', exact: true }).click();
    await expect(env).toHaveValue(`DEMO_STATE=${stateDir}`);
    await section.getByRole('button', { name: '保存设置' }).click();

    // Saving configuration must not discover or connect anything.
    await expect(section.getByTestId('mcp-settings-notice')).toContainText('已保存');
    await expect(section.getByLabel('工具目录')).not.toBeVisible();
    await expect(page.getByText('有未保存的修改')).toHaveCount(0);
    expect(existsSync(join(stateDir, 'server.pid'))).toBe(false);

    await section.getByRole('button', { name: '获取工具列表' }).click();
    const directory = section.getByLabel('工具目录');
    await expect(directory).toBeVisible();
    await expect(directory).toContainText('echo');
    await expect(directory).toContainText('目录完整');

    // HeroUI 的开关由 thumb 覆盖 pointer 事件；用键盘激活是真实用户的另一条路径，
    // 也避免测试去点一个被遮挡的 input。
    const echoSwitch = directory.getByRole('switch', { name: 'echo' });
    await echoSwitch.focus();
    await echoSwitch.press('Space');
    await expect(echoSwitch).toBeChecked();
    await section.getByRole('button', { name: '保存项目授权' }).click();
    await expect(section.getByTestId('mcp-settings-notice')).toContainText('授权');

    const grants = await (await backend.api.get(`/api/projects/${projectId}/mcp-bindings`)).json();
    expect(grants.servers).toHaveLength(1);
    expect(grants.servers[0].server_id).toBe('demo');
    expect(grants.servers[0].enabled).toBe(true);
    expect(grants.servers[0].bindings).toEqual([
      expect.objectContaining({ remote_name: 'echo', effects: ['read'], execution_mode: 'parallel' }),
    ]);

    // The backend normalizes $key on read. Saving an unrelated change must keep that exact rule.
    const path = `/api/projects/${projectId}/mcp-bindings`;
    const verification = {
      remote_name: 'read_counter', arguments: { key: '$key' }, applied_when: { field: 'count', at_least: 2 },
    };
    const saved = await backend.api.put(path, { data: {
      server_id: 'demo', expected_revision: grants.servers[0].revision, policy_revision: 'v2', enabled: true,
      bindings: [...grants.servers[0].bindings, {
        remote_name: 'bump', effects: ['write'], policy_revision: 'v2', execution_mode: 'sequential', verification,
      }],
    } });
    expect(saved.ok()).toBe(true);
    await page.setViewportSize({ width: 1366, height: 820 });
    await page.reload();
    const refreshed = await openSettings(page);
    await refreshed.getByRole('button', { name: '获取工具列表' }).click();
    await expect(refreshed.getByLabel('原操作中要核对的参数名')).toHaveValue('key');
    await expect(refreshed.getByLabel('至少达到（数值）')).toHaveValue('2');
    await refreshed.getByRole('switch', { name: 'echo' }).press('Space');
    await refreshed.getByRole('button', { name: '保存项目授权' }).click();
    await expect(refreshed.getByTestId('mcp-settings-notice')).toContainText('已保存本项目中 1 个工具');
    const final = await (await backend.api.get(path)).json();
    expect(final.servers[0].policy_revision).toBe('v2');
    expect(final.servers[0].bindings).toEqual([expect.objectContaining({
      remote_name: 'bump',
      verification: { ...verification, arguments: { key: { from_argument: 'key' } } },
    })]);

    // Discovery listed the directory only: no remote tool ran.
    expect(existsSync(join(stateDir, 'bump'))).toBe(false);
    const stored = readFileSync(configFile, 'utf-8');
    expect(stored).toContain('"server_id": "demo"');
    expect(stored).not.toContain(backendPython(repoRoot) + '\u0000');

    const status = await (await backend.api.get('/api/mcp/servers/demo/status')).json();
    expect(['live', 'idle']).toContain(status.state);
  } finally {
    await backend.stop();
  }
});

test('外部工具草稿可先保留，保存回执丢失只读核对，切换项目清掉输入中的凭据', async ({ page }) => {
  const workspace = mkdtempSync(join(tmpdir(), 'storyide-mcp-draft-'));
  const backend = await startIsolatedBackend(await freePort(), {
    STORYIDE_MCP_CONFIG_FILE: join(workspace, 'agent', 'servers.json'),
    STORYIDE_MCP_SECRETS_FILE: join(workspace, 'agent', 'secrets.json'),
  });
  try {
    await page.setViewportSize({ width: 1366, height: 820 });
    await page.goto(backend.origin);
    const section = await openSettings(page);
    await expect(section.getByTestId('mcp-empty')).toBeVisible();
    const created = await backend.api.post('/api/story/projects', { data: { project_id: 'other', name: '另一部作品' } });
    expect(created.ok()).toBe(true);
    let writes = 0;
    await page.route('**/api/mcp/servers', async route => {
      if (route.request().method() !== 'POST') return route.continue();
      writes += 1;
      const response = await route.fetch();
      expect(response.ok()).toBe(true);
      await route.fulfill({ status: 503, json: { detail: '未收到响应' } });
    });
    await section.getByRole('button', { name: '添加服务' }).click();
    await section.getByLabel('服务 ID').fill('draft-test');
    await section.getByLabel('显示名').fill('样稿校读');
    await section.getByLabel('可执行程序').fill(backendPython(repoRoot));
    await section.getByRole('button', { name: '保存设置' }).click();
    await expect(section.getByRole('alert')).toContainText('保存结果未确认');
    await expect(section.getByRole('alert')).toBeInViewport({ ratio: 0.9 });
    await expect(section.getByRole('button', { name: '重新读取设置' })).toBeInViewport();
    await expect(section.getByRole('button', { name: '保存设置' })).toBeDisabled();
    await section.getByRole('button', { name: '重新读取设置' }).click();
    await expect(section.getByText('样稿校读', { exact: true })).toBeVisible();
    expect(writes).toBe(1);

    await section.getByRole('button', { name: '编辑' }).click();
    await section.getByLabel('凭据（KEY=value）').fill('TEST=unsaved-draft');
    const requestSwitch = async () => {
      await page.getByTestId('app-nav-rail').getByRole('button', { name: '切换项目', exact: true }).click();
      const dialog = page.getByTestId('project-switcher');
      await dialog.getByRole('option').filter({ hasText: '另一部作品' }).click();
      await dialog.getByRole('button', { name: '切换项目' }).click();
      await expect(page.getByTestId('settings-switch-prompt')).toBeVisible();
    };
    await requestSwitch();
    await page.getByRole('button', { name: '留在设置' }).click();
    await expect(section.getByLabel('凭据（KEY=value）')).toHaveValue('TEST=unsaved-draft');
    await requestSwitch();
    await page.getByRole('button', { name: '放弃改动并切换' }).click();
    await expect(page.getByTestId('workspace-status')).toContainText('项目 other');
    await expect(page.getByTestId('workspace-status-bar')).toContainText('另一部作品');
    await expect(page.getByLabel('凭据（KEY=value）')).toHaveCount(0);
    expect(writes).toBe(1);
  } finally {
    await backend.stop();
  }
});
