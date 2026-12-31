import { expect, test, type Page } from '@playwright/test';

import { ensureExistingStoryWorkspace } from './existing-story-workspace';

/**
 * P1-T04：闸门开启时的前端锁定态。
 *
 * 不另起一个"enforce=true"的服务端：那会让整套浏览器门都撞 403。这里只把
 * `/api/config` 与 `/api/license` 两个**只读**响应当场改写，其余请求仍打真后端 ——
 * 这样量的是"界面拿到这个状态会怎么渲染"，而不是一个假页面。
 */

interface MockLicense {
  state: string;
  plan: string;
  license_id: string;
  holder: string;
  features: string[];
  verified: boolean;
  reason: string;
}

const FREE: MockLicense = { state: 'none', plan: '', license_id: '', holder: '', features: [], verified: false, reason: '' };
const ACTIVE: MockLicense = {
  state: 'active',
  plan: 'buyout',
  license_id: 'yxb_spec',
  holder: '作者甲',
  features: ['agent.plans', 'retrieval.local_rag'],
  verified: true,
  reason: '',
};
const INVALID: MockLicense = { ...FREE, state: 'invalid', reason: 'signature' };

let baseConfig: Record<string, unknown> = {};

test.beforeEach(async ({ request }) => {
  // 临时 vault 的初始化弹窗会挡住设置入口；先认领项目，单独跑这条才成立。
  await ensureExistingStoryWorkspace(request);
  // 配置只取一次，之后用静态响应 —— 每次请求都 route.fetch 会在收尾时留下在途请求。
  baseConfig = await (await request.get('/api/config')).json();
});

async function mockLicense(page: Page, license: MockLicense) {
  await page.route('**/api/config', (route) =>
    route.fulfill({
      json: {
        ...baseConfig,
        licenseState: license.state,
        licensePlan: license.state === 'active' ? 'buyout' : '',
        licenseEnforced: true,
      },
    }),
  );
  await page.route('**/api/license', (route) => route.fulfill({ json: license }));
}

async function openSettingsGroup(page: Page, group: string) {
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto('/');
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  await page.getByRole('button', { name: '设置', exact: true }).click();
  await page
    .getByRole('navigation', { name: '设置分组' })
    .getByRole('button', { name: group, exact: true })
    .click();
}

test('未授权 + 闸门开启：知识检索入口被锁住并说明数据不受影响', async ({ page }) => {
  await mockLicense(page, FREE);
  await openSettingsGroup(page, '知识检索与工具选择');

  const locked = page.getByTestId('capability-locked-retrieval.local_rag');
  await expect(locked).toBeVisible();
  await expect(locked).toContainText('需要买断授权');
  await expect(locked).toContainText('查看已有内容');
  await expect(page.getByTestId('knowledge-settings')).toHaveCount(0);
});

test('授权有效：知识检索按授权解锁；关于页显示持有人', async ({ page }) => {
  await mockLicense(page, ACTIVE);
  await openSettingsGroup(page, '知识检索与工具选择');
  await expect(page.getByTestId('knowledge-settings')).toBeVisible();
  await expect(page.getByTestId('capability-locked-retrieval.local_rag')).toHaveCount(0);

  await page
    .getByRole('navigation', { name: '设置分组' })
    .getByRole('button', { name: '关于', exact: true })
    .click();
  await expect(page.getByTestId('license-state')).toHaveText('已授权（买断）');
  await expect(page.getByTestId('license-holder')).toHaveText('作者甲');
});

test('授权文件无法验证：说原因，不说"过期"', async ({ page }) => {
  await mockLicense(page, INVALID);
  await openSettingsGroup(page, '关于');

  await expect(page.getByTestId('license-state')).toHaveText('授权文件无法验证');
  await expect(page.getByTestId('license-reason')).toContainText('签名校验不通过');
  await expect(page.getByTestId('about-panel')).not.toContainText('已过期');
});
