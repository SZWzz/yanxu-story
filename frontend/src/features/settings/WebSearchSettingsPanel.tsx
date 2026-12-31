import { authorErrorDetail } from '../../lib/authorLabels';
import { useEffect, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import {
  fetchWebSearchSettings,
  saveWebSearchSettings,
  type WebSearchApiKeyProvider,
  type WebSearchProvider,
  type WebSearchSettings,
} from '../../services/webSearchSettings';

const PROVIDER_OPTIONS: { id: WebSearchProvider; label: string }[] = [
  { id: 'auto', label: '自动选择' },
  { id: 'tavily', label: 'Tavily' },
  { id: 'exa', label: 'Exa' },
  { id: 'brave', label: 'Brave Search' },
  { id: 'searxng', label: 'SearXNG' },
  { id: 'duckduckgo', label: 'DuckDuckGo' },
];

const API_KEY_PROVIDERS: WebSearchApiKeyProvider[] = ['tavily', 'exa', 'brave'];

function outcomeMessage(result: { kind: string; detail?: string; message?: string }): string {
  if (result.kind === 'unauthorized') return '需要登录后才能保存。';
  if (result.kind === 'refused') return result.message || '设置没有保存。';
  return result.detail ? authorErrorDetail(result.detail) : '网页搜索设置暂时无法读取。';
}

export function WebSearchSettingsPanel({
  onDirtyChange,
  discardToken,
}: {
  onDirtyChange?: (dirty: boolean) => void;
  discardToken?: number;
} = {}) {
  const [settings, setSettings] = useState<WebSearchSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [provider, setProvider] = useState<WebSearchProvider>('auto');
  const [searxngBaseUrl, setSearxngBaseUrl] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [notice, setNotice] = useState<{ kind: 'status' | 'alert'; text: string } | null>(null);

  useEffect(() => {
    let live = true;
    void fetchWebSearchSettings().then((result) => {
      if (!live) return;
      setLoading(false);
      if (result.kind === 'ok') {
        setSettings(result.settings);
        setProvider(result.settings.provider);
        setSearxngBaseUrl(result.settings.searxngBaseUrl);
      } else {
        setNotice({ kind: 'alert', text: outcomeMessage(result) });
      }
    });
    return () => {
      live = false;
    };
  }, []);

  const dirty = settings !== null && (
    provider !== settings.provider
    || searxngBaseUrl !== settings.searxngBaseUrl
    || apiKey.trim() !== ''
  );

  useEffect(() => {
    onDirtyChange?.(dirty);
  }, [dirty, onDirtyChange]);

  useEffect(() => {
    if (discardToken === undefined || !settings) return;
    setProvider(settings.provider);
    setSearxngBaseUrl(settings.searxngBaseUrl);
    setApiKey('');
    setNotice(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [discardToken]);

  const selectedApiProvider = API_KEY_PROVIDERS.includes(provider as WebSearchApiKeyProvider)
    ? provider as WebSearchApiKeyProvider
    : null;
  const selectedKeyStatus = selectedApiProvider ? settings?.apiKeys[selectedApiProvider] : undefined;

  const autoChain = settings ? (() => {
    const entries = [
      { id: 'tavily', label: 'Tavily', status: settings.apiKeys.tavily.environment ? '系统设置' : settings.apiKeys.tavily.saved ? '本机已存' : '未配置', ready: settings.apiKeys.tavily.environment || settings.apiKeys.tavily.saved },
      { id: 'exa', label: 'Exa', status: settings.apiKeys.exa.environment ? '系统设置' : settings.apiKeys.exa.saved ? '本机已存' : '未配置', ready: settings.apiKeys.exa.environment || settings.apiKeys.exa.saved },
      { id: 'brave', label: 'Brave', status: settings.apiKeys.brave.environment ? '系统设置' : settings.apiKeys.brave.saved ? '本机已存' : '未配置', ready: settings.apiKeys.brave.environment || settings.apiKeys.brave.saved },
      { id: 'searxng', label: 'SearXNG', status: settings.searxngUrlFromEnvironment ? '系统设置' : settings.searxngBaseUrl.trim() ? '本机已存' : '未配置', ready: settings.searxngUrlFromEnvironment || settings.searxngBaseUrl.trim().length > 0 },
      { id: 'duckduckgo', label: 'DuckDuckGo（备用）', status: '免密钥可用', ready: true },
    ];
    const hitId = entries.find((item) => item.ready)?.id ?? 'duckduckgo';
    return entries.map((item) => ({ ...item, active: item.id === hitId }));
  })() : [];

  const save = async (clearApiKey = false) => {
    setSaving(true);
    setNotice(null);
    const result = await saveWebSearchSettings({
      provider,
      searxngBaseUrl,
      ...(selectedApiProvider ? { apiKeyProvider: selectedApiProvider } : {}),
      ...(selectedApiProvider && apiKey.trim() && !clearApiKey ? { apiKey } : {}),
      ...(clearApiKey && selectedApiProvider ? { clearApiKey: true } : {}),
    });
    setSaving(false);
    if (result.kind !== 'ok') {
      setNotice({ kind: 'alert', text: outcomeMessage(result) });
      return;
    }
    setSettings(result.settings);
    setProvider(result.settings.provider);
    setSearxngBaseUrl(result.settings.searxngBaseUrl);
    setApiKey('');
    setNotice({ kind: 'status', text: clearApiKey ? '已清除本机保存的密钥。' : '网页搜索设置已保存。' });
  };

  return (
    <section
      aria-label="网页搜索设置"
      data-testid="web-search-settings"
      className="w-full text-ui"
    >
      <h2 className="text-title font-semibold">网页搜索</h2>
      <p className="mt-1 max-w-2xl text-ui text-ink-2">
        密钥会加密保存在本机。如果系统已指定搜索服务或密钥，将优先使用系统设置。
      </p>

      {notice ? (
        <p role={notice.kind} className={`mt-3 text-ui ${notice.kind === 'alert' ? 'text-red' : 'text-ink-2'}`}>
          {notice.text}
        </p>
      ) : null}

      <div className="mt-4 grid gap-x-4 gap-y-4 sm:grid-cols-2">
        <ProjectSelect
          label="搜索服务"
          value={provider}
          options={PROVIDER_OPTIONS}
          disabled={loading || saving}
          description={settings?.providerFromEnvironment ? (
            <span className="text-orange">系统已指定搜索服务，这里的选择暂不生效。</span>
          ) : provider === 'auto' ? (
            '按 Tavily、Exa、Brave、SearXNG 顺序自动选用第一个已配置的服务。'
          ) : provider === 'duckduckgo' ? (
            '无需填写 API 密钥即可使用。'
          ) : undefined}
          onChange={(next) => {
            if (next === null) return;
            setProvider(next as WebSearchProvider);
            setApiKey('');
            setNotice(null);
          }}
        />

        {selectedApiProvider ? (
          <ProjectTextField
            label={`${PROVIDER_OPTIONS.find((option) => option.id === selectedApiProvider)?.label} API 密钥`}
            type="password"
            autoComplete="new-password"
            value={apiKey}
            placeholder={selectedKeyStatus?.saved ? '已安全保存；输入新密钥可替换' : '粘贴 API 密钥'}
            disabled={loading || saving || selectedKeyStatus?.environment === true}
            description={selectedKeyStatus?.environment ? (
              <span className="text-orange">当前使用系统提供的密钥，这里填写的密钥暂不生效。</span>
            ) : selectedKeyStatus?.saved ? (
              '密钥已加密保存在本机，不再显示。'
            ) : (
              '密钥会加密保存在本机。'
            )}
            onChange={setApiKey}
          />
        ) : provider === 'searxng' ? (
          <ProjectTextField
            label="SearXNG 地址"
            type="url"
            value={searxngBaseUrl}
            placeholder="https://search.example.com"
            disabled={loading || saving || settings?.searxngUrlFromEnvironment === true}
            description={settings?.searxngUrlFromEnvironment ? (
              <span className="text-orange">当前使用系统指定的地址，这里填写的地址暂不生效。</span>
            ) : (
              '远程服务需使用 HTTPS。本机地址可使用 HTTP。'
            )}
            onChange={setSearxngBaseUrl}
          />
        ) : null}
      </div>

      {provider === 'auto' && autoChain.length > 0 ? (
        <div
          data-testid="web-search-auto-status"
          className="mt-4 rounded-card border border-line bg-inset/40 p-3"
        >
          <p className="text-meta font-medium text-ink-2">自动选择优先级与当前状态</p>
          <ol className="mt-2 flex flex-wrap items-center gap-2">
            {autoChain.map((item, index) => (
              <li key={item.id} className="flex items-center gap-2">
                {index > 0 ? <span aria-hidden className="text-meta text-ink-3">→</span> : null}
                <span
                  className={
                    item.active
                      ? 'inline-flex items-center gap-1 rounded-chip border border-accent-ring bg-accent-tint px-2 py-1 text-meta font-medium text-accent-ink'
                      : 'inline-flex items-center gap-1 rounded-chip border border-line bg-field px-2 py-1 text-meta text-ink-2'
                  }
                >
                  <span>{item.label}</span>
                  <span className={item.active ? 'text-accent-ink' : item.ready ? 'text-green' : 'text-ink-3'}>
                    {item.status}
                  </span>
                  {item.active ? <span className="rounded-chip bg-surface px-1 text-meta text-accent-ink">当前使用</span> : null}
                </span>
              </li>
            ))}
          </ol>
        </div>
      ) : null}

      <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-line-soft pt-4">
        <Button
          className="h-8 rounded-control! px-3.5"
          size="sm"
          variant="accent"
          onClick={() => void save()}
          disabled={loading || saving}
        >
          {saving ? '保存中…' : '保存网页搜索设置'}
        </Button>
        {selectedApiProvider && selectedKeyStatus?.saved ? (
          <Button
            className="h-8 rounded-control! bg-field px-3.5 shadow-none hover:bg-hover"
            size="sm"
            variant="quiet"
            onClick={() => void save(true)}
            disabled={loading || saving}
          >
            清除本机密钥
          </Button>
        ) : null}
        {loading ? <span role="status" className="text-meta text-ink-3">正在读取网页搜索设置…</span> : null}
      </div>
    </section>
  );
}
