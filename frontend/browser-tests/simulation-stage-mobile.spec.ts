import { expect, test } from '@playwright/test';
import { selectAndSwitchProject } from './project-switcher';

for (const width of [320, 390]) {
  test('窄屏推演能查看视角、输入指令、切换房间和编辑阵容 ' + width, async ({ page, request }, info) => {
    const id = 'stage-small-' + width + '-' + Date.now();
    const name = '窄屏排演 ' + width;
    expect((await request.post('/api/story/projects', { data: { project_id: id, name } })).ok()).toBe(true);
    const rooms: string[] = [];
    for (const title of ['夜航人回到江南时城中所有的灯已熄灭，作者补记', '松枝']) {
      const room = await request.post('/api/projects/' + id + '/simulations', {
        data: {
          title, room_mode: 'simulation',
          cast: [
            { actor_id: 'director', role_kind: 'director', name: '导演裁判' },
            { actor_id: 'lead', role_kind: 'analyst', name: '审校分析' },
          ],
        },
      });
      expect(room.status()).toBe(201);
      rooms.push((await room.json()).group_id);
    }

    await page.setViewportSize({ width, height: width === 320 ? 568 : 844 });
    await page.goto('/');
    await page.getByRole('button', { name: '切换项目', exact: true }).click();
    await selectAndSwitchProject(page, name);
    await expect(page.getByTestId('workspace-status')).toContainText(id);
    await page.getByRole('navigation', { name: '项目内容' }).getByRole('button', { name: '推演剧场' }).click();
    const stage = page.getByTestId('simulation-stage-workspace');
    const selector = stage.getByRole('combobox', { name: '选择推演室' });
    await selector.selectOption(rooms[0]);
    const instruction = stage.getByLabel('导演干预指令');
    await expect(instruction).toHaveCount(1);
    const more = stage.getByText('更多', { exact: true });
    await more.click();
    const toggle = page.getByRole('checkbox', { name: '显示私有/导演视角' });
    await expect(toggle).toBeVisible();
    await expect(toggle).toBeInViewport({ ratio: 1 });
    await toggle.check();
    await page.keyboard.press('Escape');
    await expect(toggle).toBeHidden();
    await expect(more).toBeFocused();

    await expect(instruction).toBeVisible();
    expect(await instruction.evaluate(el => el.clientWidth)).toBeGreaterThan(100);
    await instruction.fill('让人物从后门离开。');
    await instruction.click();
    await page.screenshot({ path: info.outputPath('director-' + width + '.png') });
    await selector.selectOption(rooms[1]);
    await expect(instruction).toHaveValue('');
    await more.click();
    await expect(toggle).not.toBeChecked();
    await page.keyboard.press('Escape');
    await selector.selectOption(rooms[0]);
    await expect(instruction).toHaveValue('让人物从后门离开。');
    await stage.getByRole('button', { name: '发送指令' }).click();
    await expect(instruction).toHaveValue('');
    await expect(stage.getByText('让人物从后门离开。', { exact: true })).toBeVisible();
    const other = await request.get('/api/projects/' + id + '/simulations/' + rooms[1] + '/events');
    expect(other.ok()).toBe(true);
    expect(await other.text()).not.toContain('让人物从后门离开。');
    await stage.getByRole('tab', { name: '私有笔记' }).click();
    await expect(stage.getByText(/开启「更多」/)).toBeInViewport();
    await stage.getByRole('button', { name: '新建推演室', exact: true }).click();
    const duty = stage.getByLabel('成员 1 职责');
    await duty.fill('统筹全场');
    expect(await duty.evaluate(el => el.clientWidth)).toBeGreaterThan(100);
    await stage.getByRole('button', { name: '创建并入场' }).click({ trial: true });
    expect(await stage.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  });
}
