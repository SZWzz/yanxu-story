import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { describe, expect, it } from 'vitest';

/**
 * 巨型组件拆分（2026-11-23 审计 P3-1）。
 *
 * 四个文件加起来 10030 行：`Timeline` 2864、`Composer` 2583、
 * `EntityDetailPanel` 2546、`StoryPanel` 2037。它们不是"大"的问题，
 * 是**改一处要读三千行**的问题。
 *
 * 这条守卫钉上限，防止拆完又长回去。上限按"拆完实测 + 余量"定，
 * 不是拍脑袋的 1000。
 */

const SRC = join(process.cwd(), 'src');

/**
 * 上限按「拆完实测 + 余量」定，不是拍脑袋的 1200。
 *
 * `Timeline` 拆到 1132 行（`timeline/` 下 5 个模块共 1821 行），所以 1200 是它的上限。
 *
 * Composer 的草稿和输入建议、ProjectShell 的项目切换和会话标签、
 * Agent 客户端的分域请求各自独立后，入口按拆分后的规模收紧。
 *
 * `EntityDetailPanel` / `StoryPanel` **本轮没拆完**，上限设成当前实测值：
 * 它们的主体是单个巨型函数，状态与渲染深度耦合 —— 试过把参考面板搬出去，
 * 要传 14 个 props；把事实/认知块搬出去，要重构 `useState` 的归属。
 * 那种"拆"只是把耦合换个地方，不是降低复杂度。**留作下一轮**，
 * 上限先钉住"别再长"，而不是假装已经拆好。
 */
const LIMITS: Record<string, number> = {
  'features/agent/Timeline.tsx': 1200,
  'features/agent/Composer.tsx': 1600,
  'features/story/EntityDetailPanel.tsx': 2030,
  'features/story/StoryPanel.tsx': 2010,
  'shell/ProjectShell.tsx': 1650,
  'shell/useProjectSessionTabs.ts': 260,
  'shell/useProjectNavigationGuard.ts': 100,
  'shell/DocumentDock.tsx': 1700,
  'features/settings/SettingsPage.tsx': 400,
  'features/settings/SkillsSettingsPanel.tsx': 1020,
  'services/agent.ts': 760,
  'services/story.ts': 1443,
  'services/storyMaterials.ts': 1165,
  'state/agent.ts': 1079,
  'features/agents/AgentsWorkspace.tsx': 1347,
  'features/agents/AgentSubPages.tsx': 1280,
  'features/simulation/CustomAgentDialog.tsx': 1254,
  'features/graph/StoryGraphWorkspace.tsx': 1184,
  'features/simulation/SimulationStageWorkspace.tsx': 1162,
  'shell/AgentWorkspace.tsx': 1078,
  'features/agent/ChapterReviewReport.tsx': 1052,
};

function lineCount(path: string): number {
  return readFileSync(path, 'utf8').split('\n').length;
}

describe('巨型组件的行数上限', () => {
  for (const [file, limit] of Object.entries(LIMITS)) {
    it(`${file} 不超过 ${limit} 行`, () => {
      const actual = lineCount(join(SRC, file));
      expect(actual, `${file} 有 ${actual} 行，超过上限 ${limit}`).toBeLessThanOrEqual(limit);
    });
  }

  it('拆出来的子模块自己也不许变成新的巨石', () => {
    const offenders: string[] = [];
    for (const dir of ['features/agent', 'features/story', 'services']) {
      for (const entry of readdirSync(join(SRC, dir))) {
        const full = join(SRC, dir, entry);
        if (!statSync(full).isDirectory()) continue;
        for (const file of readdirSync(full)) {
          if (!/\.tsx?$/.test(file) || /\.test\./.test(file)) continue;
          const lines = lineCount(join(full, file));
          if (lines > 1200) offenders.push(`${relative(SRC, join(full, file))}（${lines} 行）`);
        }
      }
    }
    expect(offenders).toEqual([]);
  });
});
