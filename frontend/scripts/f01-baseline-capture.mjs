/**
 * F01 界面基线采集器（docs/superpowers/plans/2026-09-22-frontend-workspace-polish-plan.md §F01）。
 *
 * 它不做断言：这一趟只负责「量出真实形状 + 留下截图」。坐实的缺陷由 F02 转成会红的门，
 * F07 再用同一台量具复采做前后对比。跑在自己的临时 vault 上，绝不碰仓库里的 data/.storyide。
 *
 *   STORYIDE_PYTHON='<解释器绝对路径>' node frontend/scripts/f01-baseline-capture.mjs
 *
 * 解释器只从 STORYIDE_PYTHON 读：tests/test_release_paths.py 钉住 `.venv/bin/python` 那个
 * 字面量只许出现在 browser-tests/pythonCommand.ts 一处。
 */
import { mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import {
  REPO_ROOT,
  bootBackend,
  launchBrowser,
  openWorkspace,
  requireInterpreter,
} from './f01-capture-lib.mjs';

// F01 的基线 JSON 已经入库，之后的每一次修复复采都要写到旁边那一格去 ——
// 直接覆写会让「前后对比」变成「只有后」。
const OUT = process.env.F01_OUT?.trim() || join(REPO_ROOT, 'docs/implementation/f01-baseline');
const PORT = Number(process.env.F01_PORT ?? 4188);

const VIEWPORTS = [
  { name: '1440x900', width: 1440, height: 900 },
  { name: '1280x800', width: 1280, height: 800 },
  { name: '1024x768', width: 1024, height: 768 },
  { name: '390x844', width: 390, height: 844 },
];
const THEMES = ['light', 'dark'];

const python = requireInterpreter();
mkdirSync(OUT, { recursive: true });

const backend = await bootBackend({ python, port: PORT, prefix: 'f01-base' });
const { api, config, projectId, origin, vault } = backend;
const LAYOUT_KEY = 'storyide.layout.v1';

/** 三条任务：ask / auto / 一条刻意很长的中文标题，覆盖侧栏列表的三种行。 */
async function seedTasks() {
  const rows = [
    ['第二章 决裂之后的第三次回信', 'ask'],
    ['空标题任务', 'auto'],
    ['人物关系盘查：谁在第几章知道了什么——这一条标题故意写得很长，看它在窄栏里怎么截断', 'ask'],
  ];
  for (const [title, mode] of rows) {
    const res = await api.post(`/api/agent/sessions?project_id=${encodeURIComponent(projectId)}`, {
      data: { title, authorization_mode: mode },
    });
    if (!res.ok()) throw new Error(`建任务失败 ${res.status()} ${await res.text()}`);
  }
}

/**
 * 一帧之内的侧栏真相。关心的是「作者能不能用」，不是「DOM 里有没有」：
 * opacity 为 0 的元素照样能被 isVisible() 判成可见，所以命中测试与焦点可达单独量。
 */
function railProbe() {
  const aside = document.querySelector('aside[aria-label="项目与创作任务"]');
  if (!aside) return { error: 'rail-missing' };
  const boxOf = (node) => {
    if (!node) return null;
    const r = node.getBoundingClientRect();
    return { x: Math.round(r.x), width: Math.round(r.width), height: Math.round(r.height), right: Math.round(r.right) };
  };
  const toggle = aside.querySelector('button.sidebar-toggle');
  const list = document.getElementById('sidebar-task-list');
  const asideBox = aside.getBoundingClientRect();
  const tb = toggle?.getBoundingClientRect();
  const hit =
    tb && tb.width > 0 && tb.height > 0
      ? document.elementFromPoint(Math.round(tb.x + tb.width / 2), Math.round(tb.y + tb.height / 2))
      : null;
  const name = aside.querySelector('.sidebar-row .sidebar-copy');
  const nb = name?.getBoundingClientRect();
  const nameHit =
    nb && nb.width > 0 && nb.height > 0
      ? document.elementFromPoint(Math.round(nb.x + Math.min(6, nb.width / 2)), Math.round(nb.y + nb.height / 2))
      : null;
  const focusables = [...aside.querySelectorAll('button, a[href], input, select, textarea, [tabindex]:not([tabindex="-1"])')];
  // U01 判据要看的是输入区的 y：空态与工作态之间它跳不跳。
  const composer = document.querySelector('textarea[aria-label="创作要求"]');
  const cb = composer?.getBoundingClientRect();
  return {
    composer: cb
      ? {
          y: Math.round(cb.y),
          bottom: Math.round(cb.bottom),
          width: Math.round(cb.width),
          distanceToViewportBottom: Math.round(window.innerHeight - cb.bottom),
        }
      : null,
    collapsed: aside.dataset.sidebarCollapsed ?? null,
    rail: boxOf(aside),
    projectName: {
      ...boxOf(name),
      opacity: name ? Number(getComputedStyle(name).opacity) : null,
    },
    toggle: {
      ...boxOf(toggle),
      label: toggle?.getAttribute('aria-label') ?? null,
      expanded: toggle?.getAttribute('aria-expanded') ?? null,
      opacity: toggle ? Number(getComputedStyle(toggle).opacity) : null,
      clippedRightPx: toggle ? Math.max(0, Math.round(tb.right - asideBox.right)) : null,
      hitTestSelf: !!hit && !!toggle && (hit === toggle || toggle.contains(hit)),
      hitTestTarget: hit ? hit.getAttribute?.('aria-label') ?? String(hit.className ?? hit.tagName).slice(0, 30) : null,
      expandIconOpacity: (() => {
        const el = aside.querySelector('.sidebar-expand-control');
        return el ? Number(getComputedStyle(el).opacity) : null;
      })(),
      collapseIconOpacity: (() => {
        const el = aside.querySelector('.sidebar-collapse-control');
        return el ? Number(getComputedStyle(el).opacity) : null;
      })(),
    },
    // 项目名那一格被折叠时正压在按钮上：命中测试说「点到了按钮」，就说明作者看到的不是名字而是控件。
    projectNameHitTestTarget: nameHit ? nameHit.getAttribute?.('aria-label') ?? String(nameHit.className ?? nameHit.tagName).slice(0, 30) : null,
    list: {
      ...boxOf(list),
      rowCount: list ? list.querySelectorAll('li').length : 0,
      statusText: list?.querySelector('p')?.textContent?.trim().slice(0, 20) ?? null,
      firstRowOpacity: list?.firstElementChild ? Number(getComputedStyle(list.firstElementChild).opacity) : null,
    },
    // 折叠时列表内容还在焦点序列里吗（F02/F05 判据：隐藏控件退出 Tab 顺序）。
    focusables: focusables.map((node) => ({
      label: node.getAttribute('aria-label') ?? node.textContent?.trim().slice(0, 14) ?? '(无名)',
      opacity: Number(getComputedStyle(node).opacity),
      pointerEvents: getComputedStyle(node).pointerEvents,
      tabbable: node.tabIndex >= 0 && !node.hasAttribute('disabled'),
    })),
    theme: document.documentElement.classList.contains('dark') ? 'dark' : 'light',
    horizontalOverflowPx: Math.max(0, document.documentElement.scrollWidth - window.innerWidth),
    docHeight: document.documentElement.scrollHeight,
  };
}

const browser = await launchBrowser();

/** 开页口径全交给 lib：两处各写一遍「怎么等稳定」正是这棵树记过的漂移源。 */
async function openPage(viewport, theme, initLayout) {
  return openWorkspace(browser, { origin, viewport, theme, initLayout });
}

const readings = [];

async function shoot(page, name, viewport, theme) {
  const file = `${name}--${viewport.name}--${theme}.png`;
  await page.screenshot({ path: join(OUT, file) });
  return file;
}

// ── 静态基线：三档界面状态 × 四视口 × 两主题 ─────────────────────────────
const states = [
  { name: 'a-empty', note: '全新临时 vault，一条任务都没有' },
  { name: 'b-tasks', note: '三条任务（含一条长中文标题）' },
  {
    name: 'c-documents-open',
    note: '打开右侧文稿工作区之后',
    async run(page) {
      const entry = page.getByRole('button', { name: /文稿工作区|打开文稿/ }).first();
      if (await entry.count()) {
        await entry.click();
        await page.waitForTimeout(700);
      }
    },
  },
  {
    name: 'd-task-selected',
    note: '选中一条任务之后的工作态（与 a-empty 的空态比输入区 y）',
    async run(page) {
      const row = page.locator('#sidebar-task-list li > button').first();
      if (await row.count()) {
        await row.click({ force: true });
        await page.waitForTimeout(700);
      }
    },
  },
];

for (const [stateIndex, state] of states.entries()) {
  for (const viewport of VIEWPORTS) {
    for (const theme of THEMES) {
      const { ctx, page } = await openPage(viewport, theme, null);
      if (stateIndex === 0) {
        // 空态量完这一档，第一趟结束后一次性建任务，后续都带着数据量。
      }
      if (state.run) await state.run(page);
      const shot = await shoot(page, state.name, viewport, theme);
      readings.push({ kind: 'state', state: state.name, note: state.note, viewport: viewport.name, theme, shot, rail: await page.evaluate(railProbe) });
      await ctx.close();
    }
  }
  if (stateIndex === 0) await seedTasks();
}

// ── U06 交互探针：作者真会做的那几步，逐视口量「点了有没有反应」 ─────────
const probes = [
  {
    name: 'p1-narrow-click-expand',
    note: '窄视口自动折叠之后，点「展开任务侧栏」看它响不响',
    async run(page) {
      const before = await page.evaluate(railProbe);
      const button = page.getByRole('button', { name: '展开任务侧栏' });
      const count = await button.count();
      if (!count) return { before, clicked: false, reason: '没有名为「展开任务侧栏」的按钮' };
      await button.click({ force: true });
      await page.waitForTimeout(500);
      return { before, clicked: true, after: await page.evaluate(railProbe) };
    },
  },
  {
    name: 'p2-collapse-then-reload',
    note: '宽视口手动折叠，刷新之后折叠偏好还在不在、入口还在不在',
    async run(page) {
      const collapse = page.getByRole('button', { name: '折叠任务侧栏' });
      if (!(await collapse.count())) return { skipped: '当前视口没有折叠入口' };
      await collapse.click({ force: true });
      await page.waitForTimeout(400);
      const collapsed = await page.evaluate(railProbe);
      await page.reload({ waitUntil: 'domcontentloaded' });
      await page.waitForSelector('aside[aria-label="项目与创作任务"]');
      await page.waitForTimeout(500);
      return { collapsed, afterReload: await page.evaluate(railProbe), stored: await page.evaluate((k) => localStorage.getItem(k), LAYOUT_KEY) };
    },
  },
  {
    name: 'p3-corrupt-preference',
    note: '布局偏好是一个损坏的 JSON 时，界面还能不能起来',
    initLayout: '{not json',
    async run(page) {
      return { rail: await page.evaluate(railProbe) };
    },
  },
  {
    name: 'p4-narrow-maximized-doc',
    note: '窄视口下把文稿最大化，侧栏与恢复入口还剩什么',
    async run(page) {
      const entry = page.getByRole('button', { name: /文稿工作区|打开文稿/ }).first();
      if (!(await entry.count())) return { skipped: '没有文稿入口' };
      await entry.click({ force: true });
      await page.waitForTimeout(600);
      const openState = await page.evaluate(railProbe);
      const maximize = page.getByRole('button', { name: '放大' });
      if (!(await maximize.count())) return { openState, skipped: '没有放大按钮（可能落在单面模式）' };
      await maximize.click({ force: true });
      await page.waitForTimeout(600);
      const maximized = await page.evaluate(railProbe);
      const back = page.getByRole('button', { name: '返回任务' });
      const backCount = await back.count();
      if (backCount) await back.first().click({ force: true });
      await page.waitForTimeout(400);
      return { openState, maximized, backVisible: backCount > 0, afterBack: await page.evaluate(railProbe) };
    },
  },
  {
    name: 'p5-keyboard-reach',
    note: '只用键盘：折叠态下 Tab 能不能走出一条能用的导航',
    async run(page) {
      const seen = [];
      await page.evaluate(() => document.body.focus?.());
      for (let i = 0; i < 12; i += 1) {
        await page.keyboard.press('Tab');
        const stop = await page.evaluate(() => {
          const el = document.activeElement;
          if (!el || el === document.body) return null;
          const r = el.getBoundingClientRect();
          return {
            label: el.getAttribute('aria-label') ?? el.textContent?.trim().slice(0, 18) ?? el.tagName,
            opacity: Number(getComputedStyle(el).opacity),
            x: Math.round(r.x),
            width: Math.round(r.width),
            inRail: !!el.closest('aside[aria-label="项目与创作任务"]'),
          };
        });
        if (!stop) continue;
        seen.push(stop);
        if (seen.length > 1 && stop.label === seen[0].label) break;
      }
      return { stops: seen };
    },
  },
  {
    name: 'p6-invisible-but-reachable',
    note: '折叠时：看不见的行还在焦点序列里吗；以及横向溢出是谁顶出来的',
    async run(page) {
      const detail = await page.evaluate(() => {
        const aside = document.querySelector('aside[aria-label="项目与创作任务"]');
        const effectiveOpacity = (node) => {
          let value = 1;
          let el = node;
          while (el && el.nodeType === 1) {
            value *= Number(getComputedStyle(el).opacity);
            el = el.parentElement;
          }
          return Number(value.toFixed(3));
        };
        const rows = [...(document.getElementById('sidebar-task-list')?.querySelectorAll('li > button') ?? [])];
        const name = aside?.querySelector('.sidebar-row .sidebar-copy');
        // 作者把鼠标移到「应该写着任务名的那一格」，实际命中的是谁？
        const hitAt = (node) => {
          if (!node) return null;
          const r = node.getBoundingClientRect();
          if (!r.width || !r.height) return null;
          const hit = document.elementFromPoint(Math.round(r.x + r.width / 2), Math.round(r.y + r.height / 2));
          return hit ? hit.getAttribute('aria-label') ?? String(hit.className ?? hit.tagName).slice(0, 26) : null;
        };
        const overflows = [];
        if (aside) {
          for (const node of document.querySelectorAll('body *')) {
            const r = node.getBoundingClientRect();
            if (r.right > window.innerWidth + 0.5 && r.width > 0) {
              overflows.push({
                tag: node.tagName.toLowerCase(),
                cls: String(node.className ?? '').slice(0, 46),
                label: node.getAttribute?.('aria-label') ?? null,
                right: Math.round(r.right),
                width: Math.round(r.width),
              });
              if (overflows.length >= 6) break;
            }
          }
        }
        return {
          collapsed: aside?.dataset.sidebarCollapsed ?? null,
          projectName: name
            ? { effectiveOpacity: effectiveOpacity(name), hitAt: hitAt(name), text: name.textContent?.trim().slice(0, 12) }
            : null,
          rows: rows.map((row) => ({
            label: row.textContent?.trim().slice(0, 16) ?? '',
            effectiveOpacity: effectiveOpacity(row),
            tabbable: row.tabIndex >= 0,
            inViewport: (() => {
              const r = row.getBoundingClientRect();
              return r.right > 0 && r.left < window.innerWidth;
            })(),
            hitAt: hitAt(row),
          })),
          overflow: { innerWidth: window.innerWidth, scrollWidth: document.documentElement.scrollWidth, culprits: overflows },
        };
      });
      return detail;
    },
  },
];

for (const probe of probes) {
  for (const viewport of VIEWPORTS) {
    const { ctx, page } = await openPage(viewport, 'light', probe.initLayout ?? null);
    const out = await probe.run(page);
    const shot = await shoot(page, probe.name, viewport, 'light');
    readings.push({ kind: 'probe', state: probe.name, note: probe.note, viewport: viewport.name, theme: 'light', shot, probe: out });
    await ctx.close();
  }
}

await browser.close();

const summary = {
  generatedAt: new Date().toISOString(),
  backend: { origin, vault, projectId, configKeys: Object.keys(config), story: config.story },
  viewports: VIEWPORTS.map((v) => v.name),
  themes: THEMES,
  readings,
};
writeFileSync(join(OUT, 'f01-baseline.json'), JSON.stringify(summary, null, 2), 'utf8');

for (const r of readings) {
  const rail = r.kind === 'state' ? r.rail : r.probe?.after ?? r.probe?.rail ?? r.probe?.collapsed ?? r.probe?.openState ?? r.probe?.maximized ?? null;
  const t = rail?.toggle ?? {};
  console.log(
    `${r.state} ${r.viewport}${r.kind === 'state' ? ' ' + r.theme : ''}: collapsed=${rail?.collapsed} railW=${rail?.rail?.width} ` +
      `toggle="${t.label}" hitSelf=${t.hitTestSelf} clip=${t.clippedRightPx} expandIcon=${t.expandIconOpacity} ` +
      `rows=${rail?.list?.rowCount} overflowX=${rail?.horizontalOverflowPx}`,
  );
}
console.log(`\n截图与读数：${OUT}`);

await backend.stop();
