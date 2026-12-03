import { Button } from '../../components/ui/Button';
import { capabilityLabel } from '../../components/licensing/CapabilityNotice';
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
 */
export function LicensePanel() {
  const enforced = useLicensingStore((state) => state.enforced);
  const loaded = useLicensingStore((state) => state.loaded);
  const status = useLicensingStore((state) => state.status);
  const error = useLicensingStore((state) => state.error);
  const reload = useLicensingStore((state) => state.reload);

  const state = status?.state;
  const label = !loaded
    ? '正在读取…'
    : state
      ? STATE_LABEL[state]
      : error
        ? '授权状态读取失败'
        : '免费档';
  const reason = status?.reason ? REASON_LABEL[status.reason] ?? status.reason : '';

  return (
    <section aria-labelledby="license-title" className="space-y-3 border-t border-line pt-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 id="license-title" className="text-ui font-semibold text-ink">授权</h3>
        <Button size="sm" variant="quiet" disabled={!enforced || !loaded} onClick={() => void reload()}>
          重新读取
        </Button>
      </div>

      <dl className="grid grid-cols-[max-content_minmax(0,1fr)] items-center gap-x-6 gap-y-2 text-ui">
        <div className="contents">
          <dt className="text-ink-2">状态</dt>
          <dd data-testid="license-state" className="text-ink">{label}</dd>
        </div>
        {state === 'active' ? (
          <>
            <div className="contents"><dt className="text-ink-2">档位</dt><dd className="text-ink">买断</dd></div>
            <div className="contents"><dt className="text-ink-2">持有人</dt><dd data-testid="license-holder" className="min-w-0 break-words text-ink">{status?.holder || '—'}</dd></div>
            <div className="contents">
              <dt className="text-ink-2">已解锁</dt>
              <dd data-testid="license-features" className="flex min-w-0 flex-wrap gap-x-3 gap-y-1 text-ink">
                {status?.features.length
                  ? status.features.map((feature) => <span key={feature}>{capabilityLabel(feature)}</span>)
                  : '—'}
              </dd>
            </div>
          </>
        ) : null}
        {state === 'invalid' ? (
          <div className="contents">
            <dt className="text-ink-2">原因</dt>
            <dd data-testid="license-reason" className="min-w-0 break-words text-ink">{reason || '无法读取授权文件'}</dd>
          </div>
        ) : null}
      </dl>

      <p className="text-meta text-ink-3">
        授权文件放在用户配置目录的 <span className="font-mono">storyide/license.json</span>
        （macOS 为 <span className="font-mono">~/Library/Application Support/StoryIDE/license.json</span>），
        不写进作品目录、备份或导出。买断没有到期时间，换机时拷贝该文件即可。
      </p>
      {!enforced ? (
        <p data-testid="license-enforcement-off" className="text-meta text-ink-2">
          本构建未开启授权闸门（<span className="font-mono">licensing.enforce=false</span>），
          所有能力按免费档开放；安装授权后由维护者开启闸门才会按授权解锁。
        </p>
      ) : null}
      {error ? (
        <p data-testid="license-error" className="text-meta text-ink-2">
          读取授权状态失败：{error}。这不等于没有授权，可以稍后重试。
        </p>
      ) : null}
    </section>
  );
}
