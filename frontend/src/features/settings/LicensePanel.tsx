import { useRef, useState } from 'react';
import { Button } from '../../components/ui/Button';
import { capabilityLabel } from '../../components/licensing/CapabilityNotice';
import { importLicenseFile } from '../../services/license';
import { useLicensingStore } from '../../state/licensing';

const STATE_LABEL = {
  none: '免费档',
  active: '已授权（买断）',
  invalid: '授权文件无法验证',
} as const;

const REASON_LABEL: Record<string, string> = {
  bad_json: '文件不是合法的 JSON',
  bad_schema: '文件结构或字段不合法',
  product: '授权不是给这款产品的',
  plan: '授权档位不受支持',
  features: '授权里的能力列表不合法',
  signature: '签名校验不通过（文件可能被改过）',
  no_public_key: '本构建没有配置签发公钥，无法验证任何授权',
  unreadable: '文件存在但读不出来（权限或损坏）',
};

/**
 * 设置 → 关于 → 授权。
 *
 * 只读展示 + 重新读取；写入授权文件是作者/签发动作者的动作，界面不假装能"购买"。
 * 三态文案严格区分"免费档"与"无法验证"：买断没有到期时间，绝不显示"已过期"。
 *
 * 闸门关着时这一节收成一行：本构建不按授权解锁任何能力，把路径与"换机拷贝"的说明
 * 摆出来只是在解释一个这里做不到的操作。
 */
export function LicensePanel() {
  const enforced = useLicensingStore((state) => state.enforced);
  const loaded = useLicensingStore((state) => state.loaded);
  const status = useLicensingStore((state) => state.status);
  const error = useLicensingStore((state) => state.error);
  const reload = useLicensingStore((state) => state.reload);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [importing, setImporting] = useState(false);
  const [importNotice, setImportNotice] = useState<string | null>(null);

  if (!enforced) return null;

  const handleImport = async (file: File | undefined) => {
    if (!file || importing) return;
    setImporting(true);
    setImportNotice(null);
    try {
      const next = await importLicenseFile(file);
      useLicensingStore.setState({ status: next, loaded: true, error: '' });
      setImportNotice(next.state === 'active' ? '已导入并验证授权文件。' : '已导入文件，但授权校验未通过，请查看上方原因。');
    } catch (err) {
      setImportNotice(`导入失败：${err instanceof Error ? err.message : '无法读取文件'}`);
    } finally {
      setImporting(false);
    }
  };

  const state = status?.state;
  const label = !loaded
    ? '正在读取…'
    : state
      ? STATE_LABEL[state]
      : error
        ? '授权状态读取失败'
        : '免费档';
  const reason = status?.reason ? REASON_LABEL[status.reason] ?? status.reason : '';
  const row = 'grid grid-cols-[max-content_minmax(0,1fr)] items-baseline gap-x-6';

  return (
    <section aria-labelledby="license-title" className="space-y-2 border-t border-line pt-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 id="license-title" className="text-ui font-semibold text-ink">授权</h3>
        <div className="flex flex-wrap items-center gap-2">
          <input
            ref={fileInputRef}
            type="file"
            accept=".json,application/json"
            aria-label="选择授权文件"
            className="hidden"
            onChange={(event) => {
              const file = event.target.files?.[0];
              event.target.value = '';
              void handleImport(file);
            }}
          />
          <Button size="sm" variant="secondary" disabled={importing} onClick={() => fileInputRef.current?.click()}>
            {importing ? '正在导入…' : '导入授权文件…'}
          </Button>
          <Button size="sm" variant="quiet" disabled={!loaded} onClick={() => void reload()}>
            重新读取
          </Button>
        </div>
      </div>
      {importNotice ? <p role="status" className="text-meta text-ink-2">{importNotice}</p> : null}

      <div className={`${row} text-ui`}>
        <span className="text-ink-2">状态</span>
        <span className="flex flex-wrap items-baseline gap-x-2">
          <span data-testid="license-state" className="text-ink">{label}</span>
        </span>
      </div>

      {state === 'active' ? (
        <div className={`${row} text-ui`}>
          <span className="text-ink-2">持有人</span>
          <span data-testid="license-holder" className="min-w-0 break-words text-ink">{status?.holder || '—'}</span>
        </div>
      ) : null}

      {state === 'active' && status?.features.length ? (
        <div className={`${row} text-ui`}>
          <span className="text-ink-2">已解锁</span>
          <span data-testid="license-features" className="flex min-w-0 flex-wrap gap-x-3 gap-y-1 text-ink">
            {status.features.map((feature) => <span key={feature}>{capabilityLabel(feature)}</span>)}
          </span>
        </div>
      ) : null}

      {state === 'invalid' ? (
        <div className={`${row} text-ui`}>
          <span className="text-ink-2">原因</span>
          <span data-testid="license-reason" className="min-w-0 break-words text-ink">{reason || '无法读取授权文件'}</span>
        </div>
      ) : null}

      {error ? (
        <p data-testid="license-error" className="text-ui text-ink-2">
          读取失败：{error}。这不等于没有授权。
        </p>
      ) : null}

      <p className="text-meta text-ink-3">
        授权文件：用户配置目录的 <span className="font-mono">storyide/license.json</span>（沿用历史配置目录名）
        （macOS 为 <span className="font-mono">~/Library/Application Support/StoryIDE/</span>）；
        不写进作品目录、备份或导出，换机时拷贝该文件即可。
      </p>
    </section>
  );
}
