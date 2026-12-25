import { useCallback, useEffect, useState, type ReactNode } from 'react';

export type SettingsGroup =
  | 'project'
  | 'agent'
  | 'skills'
  | 'connection'
  | 'knowledge'
  | 'integrations'
  | 'appearance'
  | 'plugins'
  | 'about';

export type Load<T> =
  | { kind: 'loading' }
  | { kind: 'ready'; value: T }
  | { kind: 'failed'; message: string };

/** 读一次、改一次、拒收原话带出来——五组共用的一小块状态机。 */
export function useSettingsResource<T>(
  projectId: string,
  load: (projectId: string) => Promise<{ kind: 'ok'; settings: T } | { kind: 'unauthorized' } | { kind: 'failed'; detail: string }>,
) {
  const [state, setState] = useState<Load<T>>({ kind: 'loading' });
  const [notice, setNotice] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const reload = useCallback(async () => {
    setState({ kind: 'loading' });
    const result = await load(projectId);
    if (result.kind === 'ok') setState({ kind: 'ready', value: result.settings });
    else if (result.kind === 'unauthorized') setState({ kind: 'failed', message: '需要登录。' });
    else setState({ kind: 'failed', message: result.detail });
  }, [projectId, load]);

  useEffect(() => {
    void reload();
  }, [reload]);

  return { state, setState, notice, setNotice, saving, setSaving, reload };
}

export type SaveOutcome<T> =
  | { kind: 'ok'; settings: T }
  | { kind: 'refused'; message: string; code: string }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

/** 一个写法的共同收尾：成功换上新值；拒收把服务端原话说到屏幕上。 */
export function settleSave<T>(
  outcome: SaveOutcome<T>,
  setState: (state: Load<T>) => void,
  setNotice: (notice: string | null) => void,
  savedNote: string,
) {
  if (outcome.kind === 'ok') {
    setState({ kind: 'ready', value: outcome.settings });
    setNotice(savedNote);
    return;
  }
  if (outcome.kind === 'refused') {
    setNotice(`没有被收下（${outcome.code}）：${outcome.message}`);
    return;
  }
  setNotice(outcome.kind === 'unauthorized' ? '需要登录。' : '没有送达。');
}

export function GroupFrame({
  title,
  description,
  notice,
  footer,
  children,
}: {
  title: string;
  description?: string;
  notice: string | null;
  footer?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section aria-label={title} className="w-full text-ui">
      <h2 className="text-title font-semibold">{title}</h2>
      {description ? <p className="mt-1 text-ui text-ink-2">{description}</p> : null}
      {notice ? <p role="status" data-testid="settings-group-notice" className="mt-2 text-ui text-ink-2">{notice}</p> : null}
      <div className="mt-3 space-y-3">{children}</div>
      {footer ? <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-line pt-3">{footer}</div> : null}
    </section>
  );
}

/**
 * 设置项的字段语法（设计规范 §11.08）：**标签在上（11 / ink-3）→ 控件 → 提示句在下（11 / ink-3）**。
 */
export function Row({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <span className="text-meta text-ink-3">{label}</span>
      {children}
      {hint ? <span className="text-meta text-ink-3">{hint}</span> : null}
    </div>
  );
}
