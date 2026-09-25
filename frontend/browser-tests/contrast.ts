/**
 * WCAG 相对亮度对比度，画进 canvas 再取像素。
 *
 * Tailwind v4 的颜色是 `oklch()`，`getComputedStyle` 原样返回那串文本，拿不到能算相对亮度的
 * sRGB 三分量 —— 所以这里不是"读 CSS 变量算一下"，而是让浏览器自己把颜色落到像素上。
 * 背景要往祖先找到**第一层不透明**的：半透明的 tint 叠在什么底色上，只有问像素才知道。
 *
 * F07 把这条从 `accessibility.spec.ts` 里挪出来共用：那一趟量的是文件树标签，
 * 而 F04–F06 新加的每一处文字（正文、状态药丸、技术诊断面板）都换了颜色档，
 * 各自都该被同一把尺量一遍。
 */

import { expect, type Locator } from '@playwright/test';

export type ContrastSample = { ratio: number; foreground: string; background: string; fontSize: string };

export async function measureContrast(locator: Locator): Promise<ContrastSample> {
  const sample = await locator.evaluate((node) => {
    const rgb = (value: string): [number, number, number, number] => {
      const canvas = document.createElement('canvas');
      canvas.width = 1;
      canvas.height = 1;
      const ctx = canvas.getContext('2d');
      if (!ctx) return [0, 0, 0, 0];
      ctx.clearRect(0, 0, 1, 1);
      ctx.fillStyle = value;
      ctx.fillRect(0, 0, 1, 1);
      const [r, g, b, a] = Array.from(ctx.getImageData(0, 0, 1, 1).data);
      return [r ?? 0, g ?? 0, b ?? 0, (a ?? 0) / 255];
    };
    const channel = (raw: number) => {
      const value = raw / 255;
      return value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
    };
    const luminance = (color: [number, number, number, number]) =>
      0.2126 * channel(color[0]) + 0.7152 * channel(color[1]) + 0.0722 * channel(color[2]);

    const styles = getComputedStyle(node as HTMLElement);
    let background = 'rgba(0, 0, 0, 0)';
    let current: HTMLElement | null = node as HTMLElement;
    while (current) {
      const candidate = getComputedStyle(current).backgroundColor;
      if (candidate && rgb(candidate)[3] > 0.96) {
        background = candidate;
        break;
      }
      current = current.parentElement;
    }
    const foreground = rgb(styles.color);
    const back = rgb(background);
    const high = Math.max(luminance(foreground), luminance(back));
    const low = Math.min(luminance(foreground), luminance(back));
    return {
      ratio: Number(((high + 0.05) / (low + 0.05)).toFixed(2)),
      foreground: styles.color,
      background,
      fontSize: styles.fontSize,
    };
  });
  return sample;
}

/**
 * 门槛按字号分档：≥18.66px（或 ≥24px）算"大字"，WCAG 允许 3:1；其余一律 4.5:1。
 * 这一档必须由量到的 fontSize 决定，不能让判据自己挑一个宽松的尺子。
 */
export function expectAccessibleContrast(
  sample: ContrastSample,
  label: string,
  floor = parseFloat(sample.fontSize) >= 18.66 ? 3 : 4.5,
): void {
  expect(
    sample.ratio,
    `${label}：${sample.fontSize} / ${sample.foreground} on ${sample.background} = ${sample.ratio}:1，低于 ${floor}:1`,
  ).toBeGreaterThanOrEqual(floor);
}
