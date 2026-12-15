/**
 * 写作节奏：今天写了多少、连续写了几天。
 *
 * 口径说明（这也是它诚实的边界）：**按字数净增量累计**。切到一篇文稿时记下它的
 * 当前字数作为基线，之后每变一次就把"涨了的"记进今天；删掉的字不从当天扣除。
 * 于是它回答的是"今天新敲了多少字"，不是"今天净增了多少字"——后者会让改稿日显示负数。
 *
 * 只存本机（localStorage）。它属于"今天的状态"，不是稿件事实，不必进库，也不该
 * 跟着项目同步到别的机器上。
 */

export interface WritingDay {
  /** 这一天新敲下的字数。 */
  words: number;
  /** 这一天最后活动的时间戳，连续天数用它判"哪天算写过"。 */
  at: number;
}

export interface WritingStats {
  days: Record<string, WritingDay>;
  /** 当前会话里每篇文稿上次看到的字数；用来算增量，不持久化也无所谓。 */
  baselines: Record<string, number>;
}

const KEY = 'storyide.writing-stats.v1';

export function dayKey(timestamp: number): string {
  const date = new Date(timestamp);
  const pad = (value: number) => String(value).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

export function readWritingStats(): WritingStats {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? 'null') as Partial<WritingStats> | null;
    const days: Record<string, WritingDay> = {};
    for (const [key, value] of Object.entries(raw?.days ?? {})) {
      if (!value || typeof value !== 'object') continue;
      const words = Number((value as WritingDay).words);
      const at = Number((value as WritingDay).at);
      if (Number.isFinite(words) && words >= 0 && Number.isFinite(at)) {
        days[key] = { words, at };
      }
    }
    return { days, baselines: {} };
  } catch {
    return { days: {}, baselines: {} };
  }
}

export function writeWritingStats(stats: WritingStats): void {
  try {
    // 只留最近 120 天：再往前对"连续天数"和"今天"都没有用。
    const cutoff = Date.now() - 120 * 24 * 60 * 60 * 1000;
    const days = Object.fromEntries(
      Object.entries(stats.days).filter(([, value]) => value.at >= cutoff),
    );
    localStorage.setItem(KEY, JSON.stringify({ days }));
  } catch {
    // 存不了就只在本次会话里算，不阻断写作。
  }
}

export interface WritingProgress {
  today: number;
  streak: number;
}

/**
 * 记一次当前文稿的字数。返回记完之后今天的进度。
 *
 * `documentId` 参与基线：换文稿时基线跟着换，不会把上一章的字算到这一章头上。
 */
export function recordWords(
  stats: WritingStats,
  documentId: string,
  words: number,
  now = Date.now(),
): { stats: WritingStats; progress: WritingProgress } {
  const key = dayKey(now);
  const baseline = stats.baselines[documentId];
  const grown = baseline === undefined ? 0 : Math.max(0, words - baseline);
  const days = { ...stats.days };
  const existing = days[key];
  if (grown > 0 || existing) {
    days[key] = { words: (existing?.words ?? 0) + grown, at: now };
  }
  const next: WritingStats = {
    days,
    baselines: { ...stats.baselines, [documentId]: words },
  };
  return { stats: next, progress: progressOf(next, now) };
}

/** 今天的字数，以及截至今天的连续写作天数。 */
export function progressOf(stats: WritingStats, now = Date.now()): WritingProgress {
  const today = stats.days[dayKey(now)]?.words ?? 0;
  const cursor = new Date(now);
  // 今天还没开写不算断：从昨天往回数，连续记录到明天才算断。
  if (!(stats.days[dayKey(cursor.getTime())]?.words ?? 0)) {
    cursor.setDate(cursor.getDate() - 1);
  }
  let streak = 0;
  for (;;) {
    const day = stats.days[dayKey(cursor.getTime())];
    if (!day || day.words <= 0) break;
    streak += 1;
    cursor.setDate(cursor.getDate() - 1);
  }
  return { today, streak };
}
