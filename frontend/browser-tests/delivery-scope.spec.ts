import { expect, test } from '@playwright/test';
import { startIsolatedBackend } from './isolatedBackend';

test('手机选章不越界，单章交付只含所选正文，重开后保留署名', async ({ page }) => {
  test.setTimeout(60_000);
  const backend = await startIsolatedBackend(49765);
  try {
    const { story } = await (await backend.api.get('/api/config')).json();
    const query = '?project_id=' + encodeURIComponent(story.projectId);
    for (const [title, content] of [['第一章', '河心停着三条船。'], ['第二章', '她在栈桥下捡到一封信。']]) {
      const created = await backend.api.post('/api/story/chapters' + query, {
        data: { title, content, note_path: '章节/' + title + '.md', status: 'completed' },
      });
      expect(created.ok()).toBeTruthy();
    }
    await page.goto(backend.origin);
    const delivery = page.getByTestId('app-nav-rail').getByRole('button', { name: '交付', exact: true });
    await delivery.click();
    const trigger = page.getByTestId('delivery-chapter-scope').getByRole('button');
    for (const width of [390, 320]) {
      await page.setViewportSize({ width, height: 740 });
      await expect(trigger).toContainText('全部 2 章');
      await trigger.click();
      const choice = page.getByRole('checkbox', { name: '第二章' });
      await expect(choice).toBeVisible();
      // The popover scales into place. Measure its final touch target.
      await expect.poll(async () => (await choice.locator('..').boundingBox())?.height ?? 0)
        .toBeGreaterThanOrEqual(44);
      const box = await choice.locator('..').boundingBox();
      expect(box!.x).toBeGreaterThanOrEqual(0);
      expect(box!.x + box!.width).toBeLessThanOrEqual(width);
      if (width === 320) await choice.check();
      await page.keyboard.press('Escape');
      await expect(trigger).toBeFocused();
      await expect(choice).toBeHidden();
    }
    await expect(trigger).toContainText('已选 1 章');
    const preview = page.getByTestId('delivery-preview');
    await expect(preview).toContainText('第二章');
    await expect(preview).not.toContainText('第一章');
    await page.getByTestId('delivery-generate').click();
    const link = page.getByTestId('delivery-artifact-row').first().locator('a');
    await expect(link).toBeVisible();
    const file = await backend.api.get((await link.getAttribute('href'))!);
    expect(file.status()).toBe(200);
    const text = await file.text();
    expect(text).toContain('她在栈桥下捡到一封信。');
    expect(text).not.toContain('河心停着三条船。');
    const metadata = page.getByTestId('delivery-publication-metadata');
    await metadata.locator('summary').click();
    await page.getByLabel('出版作者').fill('未明');
    await expect(metadata).toContainText('已保存');
    await page.reload();
    await delivery.click();
    await metadata.locator('summary').click();
    await expect(page.getByLabel('出版作者')).toHaveValue('未明');
    const updated = await backend.api.get('/api/story/project' + query);
    expect(updated.ok()).toBeTruthy();
    expect((await updated.json()).publication.author).toBe('未明');
    await expect(page.getByTestId('delivery-artifact-row')).toHaveCount(1);
  } finally {
    await backend.stop();
  }
});
