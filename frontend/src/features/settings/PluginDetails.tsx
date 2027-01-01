import { NavArrowRight } from 'iconoir-react';

import type { PluginSummary } from '../../services/plugins';

const PERMISSIONS: Record<string, string> = {
  'notes:read': '读取正文',
  'notes:write': '改写正文',
  network: '联网',
  storage: '保存插件自己的数据',
  log: '记录运行日志',
  'provider:read': '读取模型服务密钥',
  'story:read': '读取故事资料',
  'story:propose': '提交待审提案',
  'agent:tools': '为智能体提供只读工具',
  'ui:pages': '添加页面和设置',
};

export function PluginPermissions({ permissions }: { permissions: string[] }) {
  if (!permissions.length) return <span className="text-meta text-ink-3">没有申请额外权限</span>;
  return (
    <span className="flex min-w-0 flex-wrap gap-2">
      {permissions.map((permission) => (
        <span key={permission} className="break-words rounded-chip bg-inset px-2 text-meta text-ink-2">
          {Object.hasOwn(PERMISSIONS, permission) ? PERMISSIONS[permission] : permission}
        </span>
      ))}
    </span>
  );
}

export function InstalledPluginDetails({ plugin }: { plugin: PluginSummary }) {
  const permissions = plugin.permissions ?? [];
  return (
    <details className="group mt-1 min-w-0">
      <summary
        aria-label={`${plugin.name} 权限与来源`}
        className="inline-flex max-w-full cursor-pointer list-none items-center gap-1 rounded-control py-1 text-meta text-ink-2 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent [&::-webkit-details-marker]:hidden"
      >
        <span className="min-w-0 break-words">
          {plugin.version ? `v${plugin.version.replace(/^[vV]/, '')} · ` : ''}
          {plugin.publisher || '未知发布者'}
          {' '}<span className="inline-block whitespace-nowrap">
            {permissions.length ? `· ${permissions.length} 项权限` : '· 无额外权限'}
          </span>
        </span>
        <NavArrowRight aria-hidden className="size-3 shrink-0 transition-transform duration-150 group-open:rotate-90 motion-reduce:transition-none" />
      </summary>
      <div className="mt-2 min-w-0 space-y-2 border-l border-line pl-3">
        <PluginPermissions permissions={permissions} />
        <p className="flex flex-wrap gap-x-2 text-meta text-ink-2">
          <span>{plugin.runtime === 'declarative' ? '纯内容包' : 'Python 插件'}</span>
          <span className="break-all font-mono">{plugin.id}</span>
        </p>
        {plugin.fingerprint ? (
          <p className="break-all font-mono text-meta text-ink-3" aria-label="发布者指纹">{plugin.fingerprint}</p>
        ) : null}
      </div>
    </details>
  );
}
