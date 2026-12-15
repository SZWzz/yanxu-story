import { describe, expect, it } from 'vitest';

import { dayKey, progressOf, recordWords, type WritingStats } from './writingStats';

const NOW = new Date('2026-12-13T10:00:00+08:00').getTime();
const empty: WritingStats = { days: {}, baselines: {} };

describe('今日字数', () => {
  it('第一次见到一篇文稿只记基线，不把已有字数算成今天写的', () => {
    const { stats, progress } = recordWords(empty, 'doc-1', 3000, NOW);

    expect(progress.today).toBe(0);
    expect(stats.baselines['doc-1']).toBe(3000);
    expect(stats.days[dayKey(NOW)]).toBeUndefined();
  });

  it('之后的增量累加到今天', () => {
    const first = recordWords(empty, 'doc-1', 3000, NOW).stats;
    const second = recordWords(first, 'doc-1', 3120, NOW + 60_000);

    expect(second.progress.today).toBe(120);
  });

  it('删字不从今天扣除，改了再写回来也不会重复计', () => {
    const first = recordWords(empty, 'doc-1', 3000, NOW).stats;
    const grown = recordWords(first, 'doc-1', 3100, NOW + 1000).stats;
    const trimmed = recordWords(grown, 'doc-1', 3050, NOW + 2000).stats;
    const again = recordWords(trimmed, 'doc-1', 3080, NOW + 3000);

    expect(again.progress.today).toBe(130);
  });

  it('换一篇文稿时基线跟着换，不把上一章的字算进来', () => {
    const first = recordWords(empty, 'doc-1', 3000, NOW).stats;
    const other = recordWords(first, 'doc-2', 800, NOW + 1000);

    expect(other.progress.today).toBe(0);
  });
});

describe('连续写作天数', () => {
  const day = (offset: number) => dayKey(NOW - offset * 24 * 60 * 60 * 1000);

  it('从今天往回数连续有字的天数', () => {
    const stats: WritingStats = {
      days: {
        [day(0)]: { words: 120, at: NOW },
        [day(1)]: { words: 300, at: NOW - 86_400_000 },
        [day(2)]: { words: 50, at: NOW - 2 * 86_400_000 },
        [day(4)]: { words: 900, at: NOW - 4 * 86_400_000 },
      },
      baselines: {},
    };

    expect(progressOf(stats, NOW)).toEqual({ today: 120, streak: 3 });
  });

  it('今天还没写时不清零，从昨天开始数', () => {
    const stats: WritingStats = {
      days: {
        [day(1)]: { words: 300, at: NOW - 86_400_000 },
        [day(2)]: { words: 50, at: NOW - 2 * 86_400_000 },
      },
      baselines: {},
    };

    expect(progressOf(stats, NOW)).toEqual({ today: 0, streak: 2 });
  });

  it('中间断了一天就归零', () => {
    const stats: WritingStats = {
      days: {
        [day(0)]: { words: 10, at: NOW },
        [day(2)]: { words: 300, at: NOW - 2 * 86_400_000 },
      },
      baselines: {},
    };

    expect(progressOf(stats, NOW)).toEqual({ today: 10, streak: 1 });
  });
});
