import type { McpServerDraft, McpToolBinding, McpVerification } from '../../services/mcpSettings';

export function serverEditor(mode: 'create' | 'edit', draft: McpServerDraft, dirty = false) {
  return {
    mode, draft, dirty,
    args: draft.args?.join('\n') ?? '',
    env: Object.entries(draft.env ?? {}).map(([key, value]) => key + '=' + value).join('\n'),
    names: draft.secret_env?.join('\n') ?? '',
    headers: draft.secret_headers?.join('\n') ?? '',
  };
}

export type ServerEditor = ReturnType<typeof serverEditor>;

function lines(value: string) {
  return value.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
}

function entries(value: string) {
  const pairs = new Map<string, string>();
  for (const line of value.split(/\r?\n/)) {
    if (!line.trim()) continue;
    const separator = line.indexOf('=');
    const name = line.slice(0, separator).trim();
    if (separator <= 0 || !name || pairs.has(name)) return null;
    pairs.set(name, line.slice(separator + 1));
  }
  return Object.fromEntries(pairs);
}

function object(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && !Array.isArray(value);
}

function stringMap(value: unknown): value is Record<string, string> {
  return object(value) && Object.entries(value).every(([key, item]) =>
    !!key && key.trim() === key && !/[=\r\n]/.test(key) && typeof item === 'string' && !/[\r\n]/.test(item));
}

const secretName = /(?:^|[_.-])(?:api[_-]?key|access[_-]?key|token|secret|password|passwd|authorization|private[_-]?key)$/i;

export function parseMcpImport(text: string, defaults: McpServerDraft) {
  let source: unknown;
  try {
    source = JSON.parse(text);
  } catch {
    return 'JSON 格式无效，请检查括号与引号。';
  }
  const list = object(source) && 'mcpServers' in source ? source.mcpServers : source;
  if (!object(list) || !Object.keys(list).length) return '未找到有效的 mcpServers 服务配置。';
  if (Object.keys(list).length > 1) return '一次只能填入一个服务，请单独粘贴要导入的那一项。';
  const [[id, config]] = Object.entries(list);
  if (!id.trim() || id.trim().length > 64) return '服务 ID 的长度应为 1 至 64 个字符。';
  if (!object(config)) return '请检查服务配置的格式。';
  const http = typeof config.url === 'string' && !!config.url.trim();
  const local = typeof config.command === 'string' && !!config.command.trim();
  if (local === http) return '请在本机程序 command 和网络地址 url 中填写一项。';
  const args = config.args ?? [];
  if (!Array.isArray(args) || !args.every(arg => typeof arg === 'string' && !/[\r\n]/.test(arg))) {
    return '请将 args 写成字符串数组，每个参数占一行。';
  }
  const headers = config.headers ?? {};
  const env = config.env ?? {};
  if (!stringMap(env) || !stringMap(headers)) return '请检查环境变量和请求头，每项的值应是单行文字。';
  if ((local && Object.keys(headers).length) || (http && (Object.keys(env).length || args.length || config.cwd))) {
    return '网络服务可以设置请求头，本机程序可以设置参数、工作目录和环境变量。请检查连接方式。';
  }

  const secret = http ? Object.entries(headers) : Object.entries(env).filter(([key]) => secretName.test(key));
  return {
    editor: serverEditor('create', {
      ...defaults,
      server_id: id.trim(),
      display_name: id.trim(),
      transport: http ? 'streamable_http' : 'stdio',
      command: local ? String(config.command) : '',
      args,
      cwd: typeof config.cwd === 'string' ? config.cwd : '',
      env: Object.fromEntries(Object.entries(env).filter(([key]) => !secretName.test(key))),
      secret_env: local ? secret.map(([key]) => key) : [],
      secret_headers: Object.keys(headers),
      url: http ? String(config.url).trim() : '',
    }, true),
    credentials: secret.map(([key, value]) => key + '=' + value).join('\n'),
  };
}

// Keep unfinished key/value pairs and blank lines in the form until the author submits.
export function serverPayload(editor: ServerEditor, secretText: string): McpServerDraft | string {
  const secrets = entries(secretText);
  if (!secrets || Object.values(secrets).some(value => !value.trim())) {
    return '请按 KEY=value 填写凭据，每行一项，名称不能重复，值不能为空。';
  }
  const { draft } = editor;
  const common = {
    server_id: draft.server_id.trim(), display_name: draft.display_name.trim(),
    transport: draft.transport, enabled: draft.enabled, protocol: draft.protocol,
    ...(Object.keys(secrets).length ? { secrets } : {}),
  };
  if (draft.transport === 'streamable_http') {
    return {
      ...common, url: draft.url, allow_loopback_http: draft.allow_loopback_http,
      secret_headers: lines(editor.headers),
    };
  }
  // A name-only edit must preserve existing multiline values and empty arguments verbatim.
  const original = serverEditor(editor.mode, draft);
  const env = editor.env === original.env ? draft.env ?? {} : entries(editor.env);
  if (!env) return '请按 KEY=value 填写普通环境变量，每行一项，名称不能重复。';
  return {
    ...common, command: draft.command, cwd: draft.cwd?.trim() || null, env,
    args: editor.args === original.args ? draft.args : editor.args.split(/\r?\n/).filter(arg => arg.trim()), secret_env: lines(editor.names),
    inherit_default_environment: draft.inherit_default_environment,
  };
}

export interface ToolChoice {
  selected: boolean;
  effects: 'read' | 'write';
  verifyTool: string;
  verifyArgument: string;
  verifyField: string;
  verifyAtLeast: string;
  original?: McpToolBinding;
  advanced?: boolean;
}

function simpleArgument(rule?: McpVerification) {
  const args = Object.entries(rule?.arguments ?? {});
  if (!args.length) return '';
  const [key, value] = args[0];
  const source = value && typeof value === 'object' && 'from_argument' in value
    ? value.from_argument : typeof value === 'string' && value.startsWith('$') ? value.slice(1) : null;
  return args.length === 1 && key === source ? key : null;
}

export function toolChoice(original?: McpToolBinding): ToolChoice {
  const recipe = original?.verification;
  const arg = simpleArgument(recipe);
  return {
    selected: !!original,
    effects: original?.effects.some(effect => effect === 'propose' || effect === 'write') ? 'write' : 'read',
    verifyTool: recipe?.remote_name ?? '',
    verifyArgument: arg ?? '',
    verifyField: recipe?.applied_when.field ?? '',
    verifyAtLeast: String(recipe?.applied_when.at_least ?? ''),
    original,
    advanced: !!recipe && (arg === null || 'equals' in recipe.applied_when),
  };
}

export function toolBinding(remote_name: string, choice: ToolChoice, policy: string): McpToolBinding | string {
  const before = toolChoice(choice.original);
  const original = choice.original;
  if (original && choice.effects === before.effects && choice.verifyTool === before.verifyTool
    && choice.verifyArgument === before.verifyArgument && choice.verifyField === before.verifyField
    && choice.verifyAtLeast === before.verifyAtLeast) return original;

  const writing = choice.effects === 'write';
  const sameEffect = original && choice.effects === before.effects;
  const binding: McpToolBinding = {
    remote_name, effects: sameEffect ? original.effects : [choice.effects],
    execution_mode: writing || original?.execution_mode === 'sequential' ? 'sequential' : 'parallel',
    policy_revision: original?.policy_revision ?? policy,
  };
  if (!writing || !choice.verifyTool.trim()) return binding;
  const arg = choice.verifyArgument.trim().replace(/^\$/, '');
  const threshold = Number(choice.verifyAtLeast.trim() || '1');
  if (!Number.isFinite(threshold)) return '请填写有效的核对数值。';
  binding.verification = {
    remote_name: choice.verifyTool.trim(),
    arguments: arg ? { [arg]: '$' + arg } : {},
    applied_when: {
      ...(choice.verifyField.trim() ? { field: choice.verifyField.trim() } : {}),
      at_least: threshold,
    },
  };
  return binding;
}
