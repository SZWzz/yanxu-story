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
    await section.getByLabel('参数（每行一个）').fill(`${demoServer}\n--stdio`);
    await section.getByLabel('普通环境变量（KEY=value）').fill(`DEMO_STATE=${stateDir}`);
    await section.getByRole('button', { name: '保存设置' }).click();

    // Saving configuration must not discover or connect anything.
    await expect(section.getByTestId('mcp-settings-notice')).toContainText('已保存');
    await expect(section.getByLabel('工具目录')).not.toBeVisible();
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
