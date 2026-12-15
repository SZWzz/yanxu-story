import { localDate } from './time';

/**
 * 侧栏/页头的任务名（2026-12-13 评审 P2）。
 *
 * 两个空标题的会话以前都叫「未命名任务」，作者在列表里无法区分（实测同一项目
 * 里有两条一模一样的行）。服务端没有标题时用创建/更新时间补一个日期，固定不漂移。
 */
export function sessionTaskTitle(session: { title?: string | null; updated_at: string }): string {
  const title = session.title?.trim();
  if (title) return title;
  const date = localDate(session.updated_at);
  return date ? `未命名任务 · ${date}` : '未命名任务';
}
