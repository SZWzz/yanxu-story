import { type Ref, useEffect, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { SegmentedControl } from '../../components/ui/SegmentedControl';
import { TEST_LABEL, useSettingsStore } from '../../state/settings';
import { useThemeStore } from '../../state/theme';

/**
 * Provider settings and the connection test (T18 第 3 步).
 *
 * The api key field is deliberately write-only: the loaded state carries `hasApiKey` and
 * the field is always empty, so a secret cannot sit in the DOM or come back on a re-render.
 * Clearing it is its own explicit action. The test line shows the server's own verdict —
 * including "this was a simulated reply", which is not the same sentence as 连接成功.
 */

export function SettingsPanel({
  projectId,
  onClose,
  ref,
}: {
  projectId: string;
  onClose: () => void;
  /** 弹层要把焦点送进对话框本体，所以容器由外面递进来（React 19：ref 就是一个 prop）。 */
  ref?: Ref<HTMLElement>;
}) {
  const settings = useSettingsStore((state) => state.settings);
  const loading = useSettingsStore((state) => state.loading);
  const saving = useSettingsStore((state) => state.saving);
  const detail = useSettingsStore((state) => state.detail);
  const notice = useSettingsStore((state) => state.notice);
  const test = useSettingsStore((state) => state.test);
  const load = useSettingsStore((state) => state.load);
  const save = useSettingsStore((state) => state.save);
  const runTest = useSettingsStore((state) => state.runTest);
  const forgetProject = useSettingsStore((state) => state.forgetProject);

  const theme = useThemeStore((state) => state.theme);
  const setTheme = useThemeStore((state) => state.setTheme);
  const [draft, setDraft] = useState({ provider: '', baseUrl: '', model: '', apiKey: '', reasoningEffort: '' });

  useEffect(() => {
    void load(projectId);
    return () => forgetProject(projectId);
  }, [projectId, load, forgetProject]);

  useEffect(() => {
    if (!settings) return;
    setDraft((current) => ({
      provider: current.provider || settings.provider,
      baseUrl: current.baseUrl || settings.baseUrl,
      model: current.model || settings.model,
      apiKey: '',
      reasoningEffort: current.reasoningEffort || settings.reasoningEffort,
    }));
  }, [settings]);

  const submit = async () => {
    const patch: Parameters<typeof save>[0] = {};
    if (draft.provider && draft.provider !== settings?.provider) patch.provider = draft.provider;
    if (draft.baseUrl && draft.baseUrl !== settings?.baseUrl) patch.baseUrl = draft.baseUrl;
    if (draft.model && draft.model !== settings?.model) patch.model = draft.model;
    if (draft.reasoningEffort && draft.reasoningEffort !== settings?.reasoningEffort) {
      patch.reasoningEffort = draft.reasoningEffort;
    }
    if (draft.apiKey) patch.apiKey = draft.apiKey.trim();
    if (Object.keys(patch).length === 0) return;
    const outcome = await save(patch);
    if (outcome === 'ok') setDraft((current) => ({ ...current, apiKey: '' }));
  };

  return (
    <section
      aria-label="模型与连接设置"
      role="dialog"
      aria-modal="true"
      tabIndex={-1}
      ref={ref}
      className="flex h-full min-h-0 flex-col gap-3 overflow-auto rounded-lg border border-line bg-surface p-4 text-[13px]"
      data-testid="settings-panel"
    >
      <header className="flex items-center gap-2">
        <h1 className="text-[15px] font-semibold">模型设置</h1>
        <span className="text-[12px] text-ink-3">
          {settings ? `${settings.provider} · ${settings.status}` : loading ? '读取中' : '未读取'}
        </span>
        <Button className="ml-auto" size="sm" variant="ghost" onClick={onClose}>
          关闭
        </Button>
      </header>

      {detail ? (
        <p role="alert" className="text-orange">
          读不到设置：{detail}
        </p>
      ) : null}
      {notice ? (
        <p role="status" data-testid="settings-notice" className="text-ink-2">
          {notice}
        </p>
      ) : null}

      <div className="grid gap-2 sm:grid-cols-2">
        <label className="flex flex-col gap-1">
          Provider
          <input
            aria-label="provider"
            className="rounded border border-line bg-inset px-2 py-1"
            value={draft.provider}
            onChange={(event) => setDraft((current) => ({ ...current, provider: event.target.value }))}
          />
        </label>
        <label className="flex flex-col gap-1">
          Model
          <input
            aria-label="model"
            className="rounded border border-line bg-inset px-2 py-1"
            value={draft.model}
            onChange={(event) => setDraft((current) => ({ ...current, model: event.target.value }))}
          />
        </label>
        <label className="flex flex-col gap-1 sm:col-span-2">
          Base URL
          <input
            aria-label="base url"
            className="rounded border border-line bg-inset px-2 py-1"
            value={draft.baseUrl}
            onChange={(event) => setDraft((current) => ({ ...current, baseUrl: event.target.value }))}
          />
        </label>
        <label className="flex flex-col gap-1 sm:col-span-2">
          API Key（{settings?.hasApiKey ? '已配置' : '未配置'}；写入后不再回显）
          {/* 名字只有一个来源：可见的那句「API Key（…）」；再给一个 aria-label 会让两边说法不一致。 */}
          <input
            type="password"
            autoComplete="off"
            className="rounded border border-line bg-inset px-2 py-1"
            value={draft.apiKey}
            onChange={(event) => setDraft((current) => ({ ...current, apiKey: event.target.value }))}
          />
        </label>
        <label className="flex flex-col gap-1">
          推理强度
          <select
            aria-label="reasoning effort"
            value={draft.reasoningEffort}
            onChange={(event) => setDraft((current) => ({ ...current, reasoningEffort: event.target.value }))}
          >
            {(settings?.reasoningEffortOptions?.length ? settings.reasoningEffortOptions : [{ value: 'none', label: 'none' }]).map(
              (option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ),
            )}
          </select>
        </label>
      </div>

      <div className="flex items-center gap-2 border-t border-line pt-2 text-[12px]" data-testid="theme-row">
        <span>主题</span>
        <SegmentedControl
          ariaLabel="主题"
          options={['浅色', '深色', '跟随系统']}
          value={theme === 'dark' ? '深色' : theme === 'system' ? '跟随系统' : '浅色'}
          onChange={(label) => setTheme(label === '深色' ? 'dark' : label === '跟随系统' ? 'system' : 'light')}
        />
      </div>

      <div className="flex flex-wrap items-center gap-2 border-t border-line pt-2">
        <Button size="sm" onClick={() => void submit()} disabled={saving}>
          保存
        </Button>
        {settings?.hasApiKey ? (
          <Button size="sm" variant="secondary" onClick={() => void save({ clearApiKey: true })} disabled={saving}>
            清除已存的密钥
          </Button>
        ) : null}
        <Button size="sm" variant="secondary" onClick={() => void runTest()} disabled={test.kind === 'testing'}>
          测试连接
        </Button>
        <span data-testid="connection-verdict" role="status" className="text-ink-2">
          {test.kind === 'unreachable'
            ? `${TEST_LABEL.unreachable}：${test.code}`
            : test.kind === 'connected'
              ? `${TEST_LABEL.connected}：${test.provider}/${test.model}`
              : TEST_LABEL[test.kind]}
        </span>
      </div>
    </section>
  );
}
