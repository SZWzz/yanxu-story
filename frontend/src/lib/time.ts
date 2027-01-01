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

const pad = (part: number) => String(part).padStart(2, '0');

/** Group versions by the same local calendar day used by their detail pane. */
export function localDayKey(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

function clockOf(date: Date): string {
  return `${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function localTime(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? '—' : clockOf(date);
}

export function localDateTime(iso: string): string {
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return iso;
  const date = new Date(then);
  /**
   * 24 小时制（2026-12-13 评审 P3）。
   *
   * 这里原来交给 `Intl` 跟机器地区走：英文机器上的中文界面会显示 `10/08, 08:37 PM`，
   * 而交付页是 `2026/10/13 15:13`、版本页是 `2026-12-12 16:36`。同一屏三种时间。
   * 现在统一成 `YYYY/MM/DD HH:mm`（当年省略年份），和界面语言一致。
   */
  const sameYear = date.getFullYear() === new Date().getFullYear();
  const year = sameYear ? '' : `${date.getFullYear()}/`;
  return `${year}${pad(date.getMonth() + 1)}/${pad(date.getDate())} ${clockOf(date)}`;
}

/** 只给日期：空标题的会话用它区分"哪一次"（2026-12-13 评审 P2）。 */
export function localDate(iso: string): string {
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return '';
  const date = new Date(then);
  const sameYear = date.getFullYear() === new Date().getFullYear();
  return `${sameYear ? '' : `${date.getFullYear()}/`}${pad(date.getMonth() + 1)}/${pad(date.getDate())}`;
}
