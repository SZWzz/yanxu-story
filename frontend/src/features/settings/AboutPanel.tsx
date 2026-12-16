import { useEffect, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { fetchAppConfig } from '../../services/config';
import { checkForAppUpdates, PROJECT_GITHUB_URL, PROJECT_RELEASES_URL, type AppUpdateResult } from '../../services/appUpdates';
import { LicensePanel } from './LicensePanel';
import { ThirdPartyNotices } from './ThirdPartyNotices';

type VersionState = { kind: 'loading' } | { kind: 'ready'; version: string; harnessVersion: string | null } | { kind: 'failed' };

function updateMessage(result: AppUpdateResult): string {
  if (result.kind === 'failed') return result.message;
  if (result.kind === 'not-found') return '未找到可公开查询的正式版本，可前往发布页查看。';
  if (result.kind === 'available') return `发现新版本 ${result.latestVersion}`;
  if (result.kind === 'current') return '当前已是最新正式版本。';
  if (result.kind === 'ahead') return `当前版本高于最新正式发布版 ${result.latestVersion}。`;
  return `找到发布版本 ${result.latestVersion}，暂时无法与当前版本比较。`;
}

export function AboutPanel() {
  const [version, setVersion] = useState<VersionState>({ kind: 'loading' });
  const [reload, setReload] = useState(0);
  const [checking, setChecking] = useState(false);
  const [update, setUpdate] = useState<AppUpdateResult | null>(null);
  const checkRequest = useRef<AbortController | null>(null);

  useEffect(() => {
    let live = true;
    const controller = new AbortController();
    setVersion({ kind: 'loading' });
    void fetchAppConfig(controller.signal).then((result) => {
      if (!live) return;
      setVersion(result.kind === 'ok' && result.config.version.trim()
        ? {
          kind: 'ready', version: result.config.version.trim(),
          harnessVersion: typeof result.config.harnessVersion === 'string' ? result.config.harnessVersion.trim() || null : null,
        } : { kind: 'failed' });
    }).catch(() => { if (live) setVersion({ kind: 'failed' }); });
    return () => { live = false; controller.abort(); };
  }, [reload]);

  useEffect(() => () => { checkRequest.current?.abort(); }, []);

  const check = async () => {
    if (version.kind !== 'ready' || checking) return;
    const controller = new AbortController();
    checkRequest.current = controller;
    setChecking(true);
    setUpdate(null);
    const result = await checkForAppUpdates(version.version, controller.signal);
    if (controller.signal.aborted) return;
    setUpdate(result);
    setChecking(false);
  };

  const linkClass = 'w-fit rounded-control text-ui text-accent-ink underline underline-offset-4 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent';
  return (
    <section aria-label="关于" className="space-y-8" data-testid="about-panel">
      <header className="flex items-center gap-4">
        <img src="/static/logo.svg" alt="" width={48} height={48} className="size-12 shrink-0" />
        <div className="min-w-0">
          <h2 className="text-title font-semibold text-ink">关于 Yanxu Story</h2>
          <p className="mt-1 text-ui text-ink-2">本地优先的长篇创作工作区</p>
        </div>
      </header>

      <dl className="grid grid-cols-[max-content_minmax(0,1fr)] items-center gap-x-6 gap-y-3 text-ui">
        <div className="contents">
          <dt className="text-ink-2">当前版本</dt>
          <dd className="flex min-w-0 flex-wrap items-center gap-3 text-ink">
            <span data-testid="about-version" className="break-all font-mono">
              {version.kind === 'ready' ? `v${version.version.replace(/^[vV]/, '')}` : version.kind === 'loading' ? '正在读取…' : '版本信息暂时无法读取'}
            </span>
            {version.kind === 'failed' ? <Button size="sm" variant="quiet" onClick={() => setReload((value) => value + 1)}>重新读取版本</Button> : null}
          </dd>
        </div>
        <div className="contents">
          <dt className="text-ink-2">Harness 版本</dt>
          <dd data-testid="about-harness-version" className="min-w-0 break-all font-mono text-ink">
            {version.kind === 'loading' ? '正在读取…' : version.kind === 'ready' && version.harnessVersion ? `v${version.harnessVersion.replace(/^[vV]/, '')}` : '暂时无法读取'}
          </dd>
        </div>
      </dl>

      <LicensePanel />

      <section aria-labelledby="about-license-title" className="space-y-2 border-t border-line pt-5">
        <h3 id="about-license-title" className="text-ui font-semibold text-ink">本软件许可</h3>
        <p className="text-ui text-ink-2">
          Yanxu Story 以 GNU Affero General Public License v3 或更高版本（AGPL-3.0-or-later）发布；
          完整许可文本见
          <a className={linkClass} href={`${PROJECT_GITHUB_URL}/blob/main/LICENSE`} target="_blank" rel="noopener noreferrer">项目仓库</a>。
          如果你修改了本程序并让用户经网络与之交互，AGPL 第 13 条要求向他们提供对应源码。
        </p>
      </section>

      <ThirdPartyNotices />

      <section aria-labelledby="about-updates-title" className="space-y-3 border-t border-line pt-5">
        <h3 id="about-updates-title" className="text-ui font-semibold text-ink">软件更新</h3>
        <div className="flex flex-wrap items-center gap-3">
          <Button size="sm" disabled={checking || version.kind !== 'ready'} onClick={() => void check()}>{checking ? '正在检查…' : '检查更新'}</Button>
          <a className={linkClass} href={PROJECT_RELEASES_URL} target="_blank" rel="noopener noreferrer">查看所有版本</a>
          {update && 'releaseUrl' in update ? (
            <a className={linkClass} href={update.releaseUrl} target="_blank" rel="noopener noreferrer">查看发布说明</a>
          ) : null}
        </div>
        {checking || update ? (
          <p role="status" aria-live="polite" aria-atomic="true" className="text-ui text-ink-2">
            {checking ? '正在查询最新版本…' : update ? updateMessage(update) : ''}
          </p>
        ) : null}
      </section>

      <section aria-labelledby="about-project-title" className="space-y-3 border-t border-line pt-5">
        <h3 id="about-project-title" className="text-ui font-semibold text-ink">项目与反馈</h3>
        <div className="flex flex-wrap gap-x-6 gap-y-2">
          <a className={linkClass} href={PROJECT_GITHUB_URL} target="_blank" rel="noopener noreferrer">GitHub · SZWzz/yanxu-story</a>
          <a className={linkClass} href={`${PROJECT_GITHUB_URL}/issues`} target="_blank" rel="noopener noreferrer">反馈问题与建议</a>
        </div>
      </section>
    </section>
  );
}
