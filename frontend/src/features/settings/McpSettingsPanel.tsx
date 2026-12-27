import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectSwitch } from '../../components/forms/ProjectSwitch';
import { ProjectTextAreaField } from '../../components/forms/ProjectTextAreaField';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { isDesktopShell } from '../../services/desktop';
import {
  deleteMcpServer,
  discoverMcpServer,
  fetchMcpServers,
  fetchMcpStatus,
  fetchProjectMcpBindings,
  saveMcpServer,
  saveProjectMcpBinding,
  type McpDiscovery,
  type McpServerDraft,
  type McpServerSummary,
  type McpStatus,
  type McpStatusState,
  type McpTransport,
  type McpToolBinding,
  type ProjectMcpGrant,
} from '../../services/mcpSettings';

const PROTOCOLS = ['2025-11-25', '2026-07-28'] as const;

const STATE_LABEL: Record<McpStatusState, string> = {
  disabled: '已停用',
  dependency_missing: '缺少 SDK',
  idle: '已配置',
  live: '连接中可用',
  stale: '目录已失效',
  failed: '失败',
  not_configured: '未配置',
};

type ToolChoice = {
  selected: boolean;
  effects: 'read' | 'write';
  sequential: boolean;
  /** 核对配方（只有写工具需要）：只读工具 + 参数映射 + 判定规则。 */
  verifyTool: string;
  verifyArgument: string;
  verifyField: string;
  verifyAtLeast: string;
};

function emptyDraft(): McpServerDraft {
  return {
    server_id: '',
    display_name: '',
    transport: 'stdio',
    protocol: '2025-11-25',
    enabled: true,
    command: '',
    args: [],
    cwd: '',
    env: {},
    secret_env: [],
    inherit_default_environment: true,
    url: '',
    secret_headers: [],
    allow_loopback_http: false,
  };
}

function draftFrom(summary: McpServerSummary): McpServerDraft {
  return {
    server_id: summary.server_id,
    display_name: summary.display_name,
    transport: summary.transport,
    protocol: summary.protocol,
    enabled: summary.enabled,
    command: summary.command ?? '',
    args: [...summary.args],
    cwd: summary.cwd ?? '',
    env: { ...summary.env },
    secret_env: [...summary.secret_env],
    inherit_default_environment: summary.inherit_default_environment,
    url: summary.url ?? '',
    secret_headers: [...summary.secret_headers],
    allow_loopback_http: summary.allow_loopback_http,
  };
}

function lines(value: string): string[] {
  return value
    .split(/\r?\n/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function keyValueLines(value: string): Record<string, string> {
  const result: Record<string, string> = {};
  for (const line of lines(value)) {
    const index = line.indexOf('=');
    if (index <= 0) continue;
    result[line.slice(0, index).trim()] = line.slice(index + 1).trim();
  }
  return result;
}

function noticeText(result: { kind: string; detail?: string; message?: string }): string {
  if (result.kind === 'unauthorized') return '需要登录后才能管理外部工具。';
  if (result.kind === 'refused') return result.message || '服务没有接受这次更改。';
  return result.detail || '外部工具设置暂时无法读取。';
}

function secretSummary(summary: McpServerSummary): string {
  const names = [...summary.secret_env, ...summary.secret_headers];
  if (names.length === 0) return '无秘密';
  const missing = names.filter((name) => summary.secret_present[name] !== true);
  if (missing.length === 0) return `${names.length} 个秘密已保存`;
  return `缺少秘密值：${missing.join('、')}`;
}

/**
 * 外部工具（MCP）设置：服务配置、显式发现、项目启用与工具绑定。
 *
 * 这一组**不执行任何业务工具**：保存配置只写用户级配置；目录读取必须由作者点「发现工具」；
 * 绑定只写项目 grant。具体调用的审批与核对仍在 Timeline 上（复用既有 interaction）。
 */
export function McpSettingsPanel({ projectId }: { projectId: string }) {
  const [servers, setServers] = useState<McpServerSummary[]>([]);
  const [storeRevision, setStoreRevision] = useState(0);
  const [statuses, setStatuses] = useState<Record<string, McpStatus>>({});
  const [grants, setGrants] = useState<Record<string, ProjectMcpGrant>>({});
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<{ kind: 'status' | 'alert'; text: string } | null>(null);
  const [editing, setEditing] = useState<{ mode: 'create' | 'edit'; draft: McpServerDraft } | null>(null);
  const [saving, setSaving] = useState(false);
  const [busyServer, setBusyServer] = useState('');
  const [discovery, setDiscovery] = useState<{ serverId: string; value: McpDiscovery } | null>(null);
  const [choices, setChoices] = useState<Record<string, ToolChoice>>({});
  const [bindingEnabled, setBindingEnabled] = useState(true);
  const [secretText, setSecretText] = useState('');
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [jsonImportOpen, setJsonImportOpen] = useState(false);
  const [jsonImportText, setJsonImportText] = useState('');
  const desktopShell = isDesktopShell();

  const projectEpochRef = useRef(0);
  useEffect(() => {
    return () => {
      projectEpochRef.current += 1;
    };
  }, [projectId]);

  const loadStatuses = useCallback(async (items: McpServerSummary[]) => {
    const epoch = projectEpochRef.current;
    const entries = await Promise.all(
      items.map(async (item) => {
        const result = await fetchMcpStatus(item.server_id);
        return [item.server_id, result.kind === 'ok' ? result.value : null] as const;
      }),
    );
    if (projectEpochRef.current !== epoch) return;
    setStatuses((current) => {
      const next = { ...current };
      for (const [serverId, status] of entries) {
        if (status) next[serverId] = status;
      }
      return next;
    });
  }, []);

  const loadServers = useCallback(async () => {
    const epoch = projectEpochRef.current;
    const result = await fetchMcpServers();
    if (projectEpochRef.current !== epoch) return;
    if (result.kind !== 'ok') {
      setLoading(false);
      setNotice({ kind: 'alert', text: noticeText(result) });
      return;
    }
    setServers(result.value.servers);
    setStoreRevision(result.value.store_revision);
    setLoading(false);
    await loadStatuses(result.value.servers);
  }, [loadStatuses]);

  const loadBindings = useCallback(async () => {
    const epoch = projectEpochRef.current;
    const result = await fetchProjectMcpBindings(projectId);
    if (projectEpochRef.current !== epoch) return;
    if (result.kind !== 'ok') {
      setNotice({ kind: 'alert', text: noticeText(result) });
      return;
    }
    const next: Record<string, ProjectMcpGrant> = {};
    for (const grant of result.value.servers) next[grant.server_id] = grant;
    setGrants(next);
  }, [projectId]);

  useEffect(() => {
    let live = true;
    void (async () => {
      if (!live) return;
      await loadServers();
      if (!live) return;
      await loadBindings();
    })();
    return () => {
      live = false;
    };
  }, [loadServers, loadBindings]);

  const dependencyMissing = useMemo(
    () => Object.values(statuses).some((status) => status.state === 'dependency_missing'),
    [statuses],
  );
  const installHint = useMemo(() => {
    const first = Object.values(statuses).find((status) => status.install_hint);
    return first?.install_hint ?? "pip install 'yanxu-harness[mcp]'";
  }, [statuses]);

  const startCreate = () => {
    setDiscovery(null);
    setSecretText('');
    setEditing({ mode: 'create', draft: emptyDraft() });
  };

  const startEdit = (summary: McpServerSummary) => {
    setDiscovery(null);
    setSecretText('');
    setEditing({ mode: 'edit', draft: draftFrom(summary) });
  };

  const patchDraft = (patch: Partial<McpServerDraft>) => {
    setEditing((current) => (current ? { ...current, draft: { ...current.draft, ...patch } } : current));
  };

  const submitDraft = async (secretText: string) => {
    if (!editing) return;
    const draft = editing.draft;
    const secrets = keyValueLines(secretText);
    const payload: McpServerDraft = {
      ...draft,
      ...(draft.transport === 'stdio' && !String(draft.cwd ?? '').trim() ? { cwd: null } : {}),
      ...(Object.keys(secrets).length > 0 ? { secrets } : {}),
    };
    setSaving(true);
    setNotice(null);
    const result = await saveMcpServer(payload, {
      ...(editing.mode === 'edit' ? { expectedRevision: storeRevision } : {}),
    });
    setSaving(false);
    if (result.kind !== 'ok') {
      setNotice({ kind: 'alert', text: noticeText(result) });
      return;
    }
    setEditing(null);
    setSecretText('');
    setNotice({ kind: 'status', text: `${result.value.display_name} 已保存。发现工具需要单独点击。` });
    await loadServers();
    await loadBindings();
  };

  const parseJsonImport = () => {
    setNotice(null);
    let parsed: unknown;
    try {
      parsed = JSON.parse(jsonImportText);
    } catch {
      setNotice({ kind: 'alert', text: 'JSON 格式无效，请检查括号与引号。' });
      return;
    }
    const obj = parsed && typeof parsed === 'object' && !Array.isArray(parsed)
      ? parsed as Record<string, unknown>
      : null;
    const serversMap = obj && obj.mcpServers && typeof obj.mcpServers === 'object' && !Array.isArray(obj.mcpServers)
      ? obj.mcpServers as Record<string, unknown>
      : obj;
    const firstEntry = serversMap ? Object.entries(serversMap)[0] : undefined;
    if (!firstEntry) {
      setNotice({ kind: 'alert', text: '未找到有效的 mcpServers 服务配置。' });
      return;
    }
    const [rawId, rawCfg] = firstEntry;
    const cfg = rawCfg && typeof rawCfg === 'object' && !Array.isArray(rawCfg)
      ? rawCfg as Record<string, unknown>
      : {};
    const isHttp = typeof cfg.url === 'string' && cfg.url.trim().length > 0;
    const args = Array.isArray(cfg.args) ? cfg.args.map((item) => String(item)) : [];
    const envObj = cfg.env && typeof cfg.env === 'object' && !Array.isArray(cfg.env)
      ? Object.fromEntries(Object.entries(cfg.env as Record<string, unknown>).map(([k, v]) => [k, String(v ?? '')]))
      : {};
    setDiscovery(null);
    setSecretText('');
    setJsonImportOpen(false);
    setJsonImportText('');
    setEditing({
      mode: 'create',
      draft: {
        ...emptyDraft(),
        server_id: rawId.trim().slice(0, 64),
        display_name: rawId.trim(),
        transport: isHttp ? 'streamable_http' : 'stdio',
        command: typeof cfg.command === 'string' ? cfg.command : '',
        args,
        cwd: typeof cfg.cwd === 'string' ? cfg.cwd : '',
        env: envObj,
        url: isHttp ? String(cfg.url).trim() : '',
      },
    });
    setNotice({ kind: 'status', text: `已从 JSON 填入「${rawId}」，请核对后点击「保存设置」。` });
  };

  const removeServer = async (summary: McpServerSummary) => {
    setBusyServer(summary.server_id);
    setNotice(null);
    const result = await deleteMcpServer(summary.server_id, storeRevision);
    setBusyServer('');
    setConfirmDeleteId(null);
    if (result.kind !== 'ok') {
      setNotice({ kind: 'alert', text: noticeText(result) });
      return;
    }
    if (discovery?.serverId === summary.server_id) setDiscovery(null);
    setNotice({
      kind: 'status',
      text: `${summary.display_name} 已删除；${result.value.revoked_grants} 个项目授权已撤销。`,
    });
    await loadServers();
    await loadBindings();
  };

  const runDiscovery = async (summary: McpServerSummary) => {
    setBusyServer(summary.server_id);
    setNotice(null);
    const result = await discoverMcpServer(summary.server_id);
    setBusyServer('');
    if (result.kind !== 'ok') {
      setNotice({ kind: 'alert', text: noticeText(result) });
      await loadStatuses(servers);
      return;
    }
    setDiscovery({ serverId: summary.server_id, value: result.value });
    const grant = grants[summary.server_id];
    const bound = new Map((grant?.bindings ?? []).map((item) => [item.remote_name, item]));
    const next: Record<string, ToolChoice> = {};
    for (const tool of result.value.tools) {
      const existing = bound.get(tool.name);
      const recipe = existing?.verification;
      const mapped = recipe ? Object.entries(recipe.arguments ?? {})[0] : undefined;
      next[tool.name] = {
        selected: Boolean(existing),
        effects: existing?.effects.includes('write') ? 'write' : 'read',
        sequential: existing?.execution_mode === 'sequential',
        verifyTool: recipe?.remote_name ?? '',
        verifyArgument: typeof mapped?.[1] === 'string' ? String(mapped[1]) : '',
        verifyField: recipe?.applied_when?.field ?? '',
        verifyAtLeast:
          typeof recipe?.applied_when?.at_least === 'number' ? String(recipe.applied_when.at_least) : '',
      };
    }
    setChoices(next);
    setBindingEnabled(grant?.enabled ?? true);
    await loadStatuses(servers);
  };

  const saveBinding = async () => {
    if (!discovery) return;
    const bindings: McpToolBinding[] = Object.entries(choices)
      .filter(([, choice]) => choice.selected)
      .map(([remoteName, choice]) => {
        const verification =
          choice.effects === 'write' && choice.verifyTool.trim()
            ? {
                remote_name: choice.verifyTool.trim(),
                arguments: choice.verifyArgument.trim()
                  ? { [choice.verifyArgument.trim().replace(/^\$/, '')]: '$' + choice.verifyArgument.trim().replace(/^\$/, '') }
                  : {},
                applied_when: {
                  ...(choice.verifyField.trim() ? { field: choice.verifyField.trim() } : {}),
                  at_least: Number(choice.verifyAtLeast.trim() || '1'),
                },
              }
            : undefined;
        return {
          remote_name: remoteName,
          effects: [choice.effects],
          execution_mode: choice.effects === 'write' || choice.sequential ? 'sequential' : 'parallel',
          policy_revision: grants[discovery.serverId]?.policy_revision ?? '1',
          ...(verification ? { verification } : {}),
        };
      });
    setSaving(true);
    setNotice(null);
    const result = await saveProjectMcpBinding(projectId, {
      server_id: discovery.serverId,
      enabled: bindingEnabled,
      bindings,
      expected_revision: grants[discovery.serverId]?.revision ?? 0,
    });
    setSaving(false);
    if (result.kind !== 'ok') {
      setNotice({ kind: 'alert', text: noticeText(result) });
      return;
    }
    setNotice({
      kind: 'status',
      text: `已保存 ${bindings.length} 个工具的绑定。外部写操作在调用时仍需逐次批准。`,
    });
    await loadBindings();
  };

  return (
    <section aria-label="外部工具（MCP）" className="w-full text-ui">
      <h2 className="text-title font-semibold">外部工具（MCP）</h2>
      <p className="mt-1 text-ui text-ink-2">
        连接外部 MCP 服务。配置保存在本机；每个项目单独授权，不会自动连接。
      </p>

      {dependencyMissing ? (
        <p role="status" data-testid="mcp-dependency-missing" className="mt-2 text-ui text-ink-2">
          当前部署没有安装可选的 MCP 组件，外部工具暂不可用；本地写作与本地工具不受影响。
          {desktopShell ? '请更新桌面客户端或联系支持。' : <>安装提示：<code>{installHint}</code></>}
        </p>
      ) : null}
      {notice ? (
        <p
          role={notice.kind === 'alert' ? 'alert' : 'status'}
          data-testid="mcp-settings-notice"
          className="mt-2 text-ui text-ink-2"
        >
          {notice.text}
        </p>
      ) : null}

      <div className="mt-3 flex flex-wrap items-center gap-3">
        <Button size="sm" variant="accent" onClick={startCreate}>添加服务</Button>
        <Button size="sm" variant="secondary" onClick={() => setJsonImportOpen((open) => !open)}>粘贴 JSON 导入</Button>
        <span className="text-meta text-ink-3">凭据仅保存在本机，不会随项目备份导出。</span>
      </div>

      {jsonImportOpen ? (
        <div className="mt-3 space-y-2 rounded-card border border-line bg-inset/40 p-3">
          <ProjectTextAreaField
            label="mcpServers JSON"
            ariaLabel="mcpServers JSON"
            value={jsonImportText}
            onChange={setJsonImportText}
            rows={5}
            placeholder='{"mcpServers":{"demo":{"command":"npx","args":["-y","..."]}}}'
          />
          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" variant="primary" disabled={!jsonImportText.trim()} onClick={parseJsonImport}>解析并填入</Button>
            <Button size="sm" variant="quiet" onClick={() => setJsonImportOpen(false)}>取消</Button>
          </div>
        </div>
      ) : null}

      {loading ? <p className="mt-3 text-meta text-ink-3">正在读取…</p> : null}
      {!loading && servers.length === 0 ? (
        <div className="mt-4 rounded-card border border-dashed border-line bg-inset/40 px-5 py-8 text-center" data-testid="mcp-empty">
          <p className="text-ui font-medium text-ink">还没有配置外部工具服务</p>
          <p className="mt-1 text-meta text-ink-3">
            连接 MCP 服务后，可在这里点击「发现工具」读取可用能力，再按项目授权给智能体使用。
          </p>
        </div>
      ) : null}

      <ul className="mt-3 space-y-2" aria-label="已配置的外部服务">
        {servers.map((server) => {
          const status = statuses[server.server_id];
          const grant = grants[server.server_id];
          return (
            <li key={server.server_id} className="rounded-control border border-line p-3">
              <div className="flex flex-wrap items-center gap-2">
                <strong>{server.display_name}</strong>
                <span className="text-meta text-ink-3">{server.server_id}</span>
                <span className="text-meta text-ink-3">
                  {server.transport === 'stdio' ? `stdio · ${server.protocol}` : `HTTP · ${server.protocol}`}
                </span>
                <span data-testid={`mcp-state-${server.server_id}`} className="text-meta text-ink-2">
                  {status ? STATE_LABEL[status.state] : '状态未知'}
                </span>
                <span className="text-meta text-ink-3">{secretSummary(server)}</span>
              </div>
              <p className="mt-1 text-meta text-ink-3">
                {status?.state === 'failed' || status?.state === 'stale'
                  ? status.last_error || status.reason
                  : status?.reason || '尚未发现目录'}
              </p>
              <p className="mt-1 text-meta text-ink-3">
                项目授权：{grant ? `${grant.enabled ? '已启用' : '已停用'} · ${grant.bindings.length} 个工具 · rev ${grant.revision}` : '未授权'}
              </p>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <Button
                  onClick={() => void runDiscovery(server)}
                  disabled={busyServer === server.server_id}
                >
                  {busyServer === server.server_id ? '正在发现…' : '发现工具'}
                </Button>
                <Button variant="secondary" onClick={() => startEdit(server)}>
                  编辑
                </Button>
                <Button
                  variant="ghost"
                  onClick={() => setConfirmDeleteId(server.server_id)}
                  disabled={busyServer === server.server_id}
                >
                  删除
                </Button>
              </div>
              {confirmDeleteId === server.server_id ? (
                <div role="group" aria-label={`确认删除 ${server.display_name}`} className="mt-2 flex flex-wrap items-center gap-2 rounded-control border border-red/30 bg-red-tint/30 px-3 py-2 text-meta text-ink">
                  <span>确定删除外部服务「{server.display_name}」吗？相关项目授权将同时撤销。</span>
                  <Button
                    size="xs"
                    variant="secondary"
                    className="text-red"
                    disabled={busyServer === server.server_id}
                    onClick={() => void removeServer(server)}
                  >
                    确认删除
                  </Button>
                  <Button
                    size="xs"
                    variant="quiet"
                    disabled={busyServer === server.server_id}
                    onClick={() => setConfirmDeleteId(null)}
                  >
                    取消删除
                  </Button>
                </div>
              ) : null}
            </li>
          );
        })}
      </ul>

      {editing ? (
        <form
          aria-label={editing.mode === 'create' ? '添加外部服务' : '编辑外部服务'}
          className="mt-4 space-y-3 rounded-card border border-line p-3"
          onSubmit={(event) => {
            event.preventDefault();
            void submitDraft(secretText);
          }}
        >
          <ProjectTextField
            label="服务 ID"
            value={editing.draft.server_id}
            onChange={(value) => patchDraft({ server_id: value })}
            description="小写字母/数字/._-，最长 64；创建后不可改。"
            readOnly={editing.mode === 'edit'}
            required
          />
          <ProjectTextField
            label="显示名"
            value={editing.draft.display_name}
            onChange={(value) => patchDraft({ display_name: value })}
          />
          <ProjectSelect
            label="传输"
            value={editing.draft.transport}
            options={[
              { id: 'stdio', label: 'stdio（本地子进程）' },
              { id: 'streamable_http', label: 'Streamable HTTP（远端/loopback）' },
            ]}
            onChange={(value) => patchDraft({ transport: (value ?? 'stdio') as McpTransport })}
          />
          <ProjectSelect
            label="协议"
            value={editing.draft.protocol}
            options={PROTOCOLS.map((item) => ({ id: item, label: item }))}
            onChange={(value) => patchDraft({ protocol: value ?? '2025-11-25' })}
          />
          {editing.draft.transport === 'stdio' ? (
            <>
              <ProjectTextField
                label="可执行程序"
                value={editing.draft.command ?? ''}
                onChange={(value) => patchDraft({ command: value })}
                description="按 argv 直接启动，不经过 shell；这是宿主进程权限，不是项目沙箱。"
                required
              />
              <ProjectTextAreaField
                label="参数（每行一个）"
                value={(editing.draft.args ?? []).join('\n')}
                onChange={(value) => patchDraft({ args: lines(value) })}
                rows={3}
              />
              <ProjectTextField
                label="工作目录"
                value={editing.draft.cwd ?? ''}
                onChange={(value) => patchDraft({ cwd: value })}
              />
              <ProjectTextAreaField
                label="非秘密环境变量（KEY=value）"
                value={Object.entries(editing.draft.env ?? {}).map(([key, value]) => `${key}=${value}`).join('\n')}
                onChange={(value) => patchDraft({ env: keyValueLines(value) })}
                rows={2}
              />
              <ProjectTextAreaField
                label="秘密环境变量名（每行一个）"
                value={(editing.draft.secret_env ?? []).join('\n')}
                onChange={(value) => patchDraft({ secret_env: lines(value) })}
                rows={2}
                description="只写名字；值在下方「秘密值」填写。"
              />
              <ProjectSwitch
                label="继承宿主默认环境"
                checked={editing.draft.inherit_default_environment !== false}
                onChange={(checked) => patchDraft({ inherit_default_environment: checked })}
                description="默认只继承 HOME/PATH 等白名单，不会继承 Provider 密钥。"
              />
            </>
          ) : (
            <>
              <ProjectTextField
                label="服务地址"
                value={editing.draft.url ?? ''}
                onChange={(value) => patchDraft({ url: value })}
                description="必须 https；明文 http 只允许显式允许的 loopback。不要把凭据写进 URL。"
                required
              />
              <ProjectTextAreaField
                label="秘密请求头名（每行一个）"
                value={(editing.draft.secret_headers ?? []).join('\n')}
                onChange={(value) => patchDraft({ secret_headers: lines(value) })}
                rows={2}
              />
              <ProjectSwitch
                label="允许 loopback 明文 HTTP"
                checked={editing.draft.allow_loopback_http === true}
                onChange={(checked) => patchDraft({ allow_loopback_http: checked })}
                description="仅用于本机服务；远端明文地址会被拒绝。"
              />
            </>
          )}
          <ProjectSwitch
            label="启用这个服务"
            checked={editing.draft.enabled !== false}
            onChange={(checked) => patchDraft({ enabled: checked })}
          />
          <ProjectTextAreaField
            name="mcp-secrets"
            label="秘密值（KEY=value，只写）"
            value={secretText}
            onChange={setSecretText}
            rows={2}
            description="留空表示不改动；已保存的值不回显。"
          />
          <div className="flex flex-wrap items-center gap-2">
            <Button type="submit" disabled={saving}>
              {saving ? '保存中…' : '保存设置'}
            </Button>
            <Button type="button" variant="secondary" onClick={() => setEditing(null)}>
              取消
            </Button>
          </div>
        </form>
      ) : null}

      {discovery ? (
        <section className="mt-4 space-y-3 rounded-card border border-line p-3" aria-label="工具目录">
          <h3 className="text-title font-semibold">工具目录：{discovery.serverId}</h3>
          <p className="text-meta text-ink-3">
            {discovery.value.tools.length} 个工具 · {discovery.value.pages_read} 页 ·
            {discovery.value.complete ? ' 目录完整' : ' 目录不完整'} · {discovery.value.protocol}
          </p>
          <ul className="space-y-2">
            {discovery.value.tools.map((tool) => {
              const choice = choices[tool.name] ?? {
                selected: false,
                effects: 'read' as const,
                sequential: false,
                verifyTool: '',
                verifyArgument: '',
                verifyField: '',
                verifyAtLeast: '',
              };
              return (
                <li key={tool.name} className="rounded-control border border-line p-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <ProjectSwitch
                      label={tool.name}
                      checked={choice.selected}
                      onChange={(checked) =>
                        setChoices((current) => ({
                          ...current,
                          [tool.name]: { ...choice, selected: checked },
                        }))
                      }
                      disabled={!tool.schema_ok}
                    />
                    <ProjectSelect
                      label="效果"
                      value={choice.effects}
                      options={[
                        { id: 'read', label: '只读' },
                        { id: 'write', label: '有副作用（每次调用需批准）' },
                      ]}
                      onChange={(value) =>
                        setChoices((current) => ({
                          ...current,
                          [tool.name]: { ...choice, effects: value === 'write' ? 'write' : 'read' },
                        }))
                      }
                      disabled={!choice.selected}
                    />
                  </div>
                  {choice.selected && choice.effects === 'write' ? (
                    <div className="mt-2 flex flex-col gap-1 rounded-control border border-line p-2">
                      <span className="text-meta text-ink-3">
                        核对配方（可选）：结果未知时只调用这个只读工具取证，不重跑写。
                      </span>
                      <ProjectSelect
                        label="核对用的只读工具"
                        value={choice.verifyTool || null}
                        options={[
                          { id: '', label: '不配置（保持结果未知）' },
                          ...discovery.value.tools
                            .filter((item) => item.name !== tool.name && item.schema_ok)
                            .map((item) => ({ id: item.name, label: item.name })),
                        ]}
                        onChange={(value) =>
                          setChoices((current) => ({
                            ...current,
                            [tool.name]: { ...choice, verifyTool: value ?? '' },
                          }))
                        }
                      />
                      {choice.verifyTool ? (
                        <>
                          <ProjectTextField
                            label="原调用里的业务参数名"
                            value={choice.verifyArgument}
                            onChange={(value) =>
                              setChoices((current) => ({
                                ...current,
                                [tool.name]: { ...choice, verifyArgument: value },
                              }))
                            }
                            description="核对时会把这个参数从原调用里复制过去（例如 key）。"
                          />
                          <ProjectTextField
                            label="证据字段（可留空=整个结构化结果）"
                            value={choice.verifyField}
                            onChange={(value) =>
                              setChoices((current) => ({
                                ...current,
                                [tool.name]: { ...choice, verifyField: value },
                              }))
                            }
                          />
                          <ProjectTextField
                            label="至少达到（数值）"
                            value={choice.verifyAtLeast}
                            onChange={(value) =>
                              setChoices((current) => ({
                                ...current,
                                [tool.name]: { ...choice, verifyAtLeast: value },
                              }))
                            }
                            description="例如计数类证据填 1：≥1 视为已经落地。"
                          />
                        </>
                      ) : null}
                    </div>
                  ) : null}
                  <p className="mt-1 text-meta text-ink-3">{tool.description}</p>
                  {!tool.schema_ok ? (
                    <p role="alert" className="mt-1 text-meta text-ink-3">
                      参数 schema 不可用，不能绑定：{tool.schema_error}
                    </p>
                  ) : null}
                </li>
              );
            })}
          </ul>
          <ProjectSwitch
            label="在项目中启用这个服务"
            checked={bindingEnabled}
            onChange={setBindingEnabled}
          />
          <div className="flex flex-wrap items-center gap-2">
            <Button onClick={() => void saveBinding()} disabled={saving}>
              {saving ? '保存中…' : '保存项目绑定'}
            </Button>
            <span className="text-meta text-ink-3">
              未勾选的工具不会被声明、也不能执行；绑定之后重新开始一回合才生效。
            </span>
          </div>
        </section>
      ) : null}
    </section>
  );
}
