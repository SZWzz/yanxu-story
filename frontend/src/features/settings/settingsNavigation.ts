import type { WorkspaceSection } from '../../domain/workspace';
import type { SettingsGroup } from './settingsShared';

const GROUPS: { id: SettingsGroup; label: string; scope: 'project' | 'global' }[] = [
  { id: 'project', label: '项目与工作区', scope: 'project' },
  { id: 'agent', label: '对话与默认智能体', scope: 'project' },
  { id: 'skills', label: '技能库', scope: 'project' },
  { id: 'connection', label: '模型服务', scope: 'global' },
  { id: 'knowledge', label: '知识检索与工具选择', scope: 'global' },
  { id: 'integrations', label: '网页搜索与外部工具', scope: 'global' },
  { id: 'appearance', label: '外观与排版', scope: 'global' },
  { id: 'plugins', label: '插件', scope: 'global' },
  { id: 'about', label: '关于', scope: 'global' },
];

export interface PluginSettingsPage {
  section: WorkspaceSection;
  title: string;
  pluginId: string;
}

/** One entry in the settings sidebar: a built-in group or an enabled plugin page. */
export type SettingsEntry = SettingsGroup | WorkspaceSection;

const aliases: Record<SettingsGroup, string> = {
  project: '名称 简介 草稿节奏 字数 目标 备份 恢复 导入 导出 路径 存储 删除',
  agent: '主笔 主执笔 授权 权限 审批',
  skills: 'skillhub 技能包 安装',
  connection: '服务商 API Key 密钥 地址 连接 超时 上下文 推理 思考 快速模型',
  knowledge: 'RAG 向量 embedding 排序 reranker 索引 语义路由 试搜',
  integrations: '联网 MCP 搜索引擎',
  appearance: '主题 深色 浅色 字体 字号 行距 阅读 侧栏 界面 宽度 缩进',
  plugins: '扩展 安装',
  about: '版本 更新 许可证 反馈',
};

export function settingsNavigation(pluginPages: PluginSettingsPage[], query: string) {
  const projectEntries: { id: SettingsEntry; label: string }[] = GROUPS
    .filter((row) => row.scope === 'project')
    .map((row) => ({ id: row.id, label: row.label }));
  const globalEntries: { id: SettingsEntry; label: string }[] = [
    ...GROUPS.filter((row) => row.scope === 'global' && row.id !== 'about').map((row) => ({ id: row.id, label: row.label })),
    ...pluginPages.map((page) => ({ id: page.section, label: page.title })),
    ...GROUPS.filter((row) => row.id === 'about').map((row) => ({ id: row.id, label: row.label })),
  ];
  const mobileOptions = [
    ...projectEntries.map((row) => ({ id: row.id, label: `当前项目 · ${row.label}` })),
    ...globalEntries.map((row) => ({ id: row.id, label: `全局 · ${row.label}` })),
  ];
  const searchWords = query.trim().toLowerCase().split(/\s+/);
  const matches = (row: { id: SettingsEntry; label: string }) => {
    const keywords = row.id.startsWith('plugin:') ? '插件' : aliases[row.id as SettingsGroup];
    const label = `${row.label} ${keywords}`.toLowerCase();
    return searchWords.every(word => label.includes(word));
  };
  const projectMatches = projectEntries.filter(matches);
  const globalMatches = globalEntries.filter(matches);
  const results = [...projectMatches, ...globalMatches];
  return { mobileOptions, projectMatches, globalMatches, results };
}
