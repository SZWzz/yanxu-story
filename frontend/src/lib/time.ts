/**
 * 时间读数只有这一处口径（F05）。
 *
 * 之前侧栏直出 `session.updated_at` —— 一串 `2026-09-20T11:00:00Z` 是界面里最难读的东西，
 * 而它要回答的问题其实是"这一格多久没动了"。相对话用天真的整数秒算，不用 `Intl.RelativeTimeFormat`：
 * 后者会把"5 分钟前"写成"5 分鐘前 / 5 分钟前"随 locale 漂移，判据在 CI 上就成了碰运气。
 * 绝对那一档才交给 `Intl`，因为日期本身就是要按作者机器的历法与地区排版。
 */

const MINUTE = 60;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

/** `null` 表示这一串解析不出来 —— 量不到就明说，不许编一个时间给作者看。 */
export function relativeDuration(iso: string, now: number = Date.now()): { text: string; past: boolean } | null {
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return null;
  const seconds = Math.round((now - then) / 1000);
  const past = seconds >= 0;
  const abs = Math.abs(seconds);
  if (abs < 45) return { text: '刚刚', past };
  if (abs < HOUR) return { text: `${Math.round(abs / MINUTE)} 分钟`, past };
  if (abs < DAY) return { text: `${Math.round(abs / HOUR)} 小时`, past };
  if (abs < 30 * DAY) return { text: `${Math.round(abs / DAY)} 天`, past };
  return null;
}

/** 三天内说"多久以前"，再旧的就给本地日期时间：作者要的是"哪一版"，不是"几万个分钟前"。 */
export function updatedLabel(iso: string, now: number = Date.now()): string {
  const relative = relativeDuration(iso, now);
  if (relative && relative.past) return relative.text === '刚刚' ? '刚刚' : `${relative.text}前`;
  return localDateTime(iso);
}

export function localDateTime(iso: string): string {
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return iso;
  const date = new Date(then);
  const sameYear = date.getFullYear() === new Date().getFullYear();
  return new Intl.DateTimeFormat(undefined, {
    ...(sameYear ? {} : { year: 'numeric' }),
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date);
}
