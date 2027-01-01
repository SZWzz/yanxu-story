import { type Ref, useCallback, useEffect, useId, useState } from 'react';
import { Disclosure } from '@heroui/react';
import { Search } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { PROJECT_FIELD_CLASS } from '../../components/forms/fieldStyles';
import './settings-page.css';
import { CapabilityGate } from '../../components/licensing/CapabilityNotice';
import { pluginSection, type WorkspaceSection } from '../../domain/workspace';
import { fetchPlugins, type PluginPageSummary } from '../../services/plugins';
import { PluginPageHost } from '../plugins/PluginPageHost';
import { PluginSlotHost, type PluginSlotContribution } from '../plugins/PluginSlotHost';
import { AboutPanel } from './AboutPanel';
import { DefaultAgentQuickCard } from './DefaultAgentQuickCard';
import { PluginSettingsForm } from './PluginSettingsForm';
import { PluginsSettingsPanel } from './PluginsSettingsPanel';
import { AgenticGroup } from './SettingsAgenticGroup';
import { SettingsIntegrationsGroup } from './SettingsIntegrationsGroup';
import { SettingsPanel } from './SettingsPanel';
import { AppearanceGroup, ProjectGroup } from './SettingsProjectAndAppearance';
import { ProviderGroup } from './SettingsProviderSection';
import { RetrievalGroup } from './SettingsRetrievalSection';
import { SemanticRoutingGroup } from './SettingsSemanticRoutingGroup';
import { settingsNavigation, type PluginSettingsPage, type SettingsEntry } from './settingsNavigation';
import { SkillsSettingsPanel } from './SkillsSettingsPanel';
import { WorkspacePanel } from './WorkspacePanel';

export type { SettingsGroup } from './settingsShared';

export function SettingsPage({
  projectId,
  projectName,
  connectionRequest = 0,
  onClose,
  onNavigateSection,
  onSwitchProject,
  visible = true,
  onDirtyChange,
  discardToken,
  ref,
}: {
  projectId: string;
  projectName: string;
  /** 仅模型选择器等明确指向模型服务的入口递增，普通设置入口保留上次位置。 */
  connectionRequest?: number;
  onClose: () => void;
  onNavigateSection?: (section: WorkspaceSection) => void;
  onSwitchProject?: (projectId: string) => void;
  /** 外壳把设置藏起来时显式传 false：藏着的面板不吃焦点、不吃快捷键（B06 步骤 3）。 */
  visible?: boolean;
  /** 这一页里还有没有未保存的改动（切项目要拿它拦一下）。 */
  onDirtyChange?: (dirty: boolean) => void;
  /** 递增即「放弃本地改动」：各组把自己的输入还原到服务端那一版。 */
  discardToken?: number;
  ref?: Ref<HTMLElement>;
}) {
  const [group, setGroup] = useState<SettingsEntry>('connection');
  const [visitedGroups, setVisitedGroups] = useState<SettingsEntry[]>(['connection']);
  const [query, setQuery] = useState('');
  const selectGroup = useCallback((next: SettingsEntry) => {
    setQuery('');
    setVisitedGroups((groups) => groups.includes(next) ? groups : [...groups, next]);
    setGroup(next);
  }, []);

  useEffect(() => {
    if (connectionRequest > 0) selectGroup('connection');
  }, [connectionRequest, selectGroup]);

  // Plugin pages with `nav: "settings"` sit right before 关于.
  const [pluginPages, setPluginPages] = useState<PluginSettingsPage[]>([]);
  useEffect(() => {
    let live = true;
    const load = () => {
      void fetchPlugins().then((result) => {
        if (!live) return;
        if (result.kind !== 'ok') {
          setPluginPages([]);
          return;
        }
        setPluginPages(result.plugins.flatMap((plugin) => (plugin.enabled
          ? (plugin.pages ?? [])
            .filter((page: PluginPageSummary) => page.nav === 'settings')
            .map((page) => ({
              section: pluginSection(plugin.id, page.id),
              title: page.title,
              pluginId: plugin.id,
            }))
          : [])));
      }).catch(() => {
        if (live) setPluginPages([]);
      });
    };
    load();
    window.addEventListener('storyide:plugins-changed', load);
    return () => {
      live = false;
      window.removeEventListener('storyide:plugins-changed', load);
    };
  }, []);

  useEffect(() => {
    if (group.startsWith('plugin:') && !pluginPages.some((page) => page.section === group)) {
      selectGroup('connection');
    }
  }, [group, pluginPages, selectGroup]);

  const { mobileOptions, projectMatches, globalMatches, results } = settingsNavigation(pluginPages, query);

  const [advancedRetrievalOpen, setAdvancedRetrievalOpen] = useState(false);
  const [advancedRetrievalMounted, setAdvancedRetrievalMounted] = useState(false);
  const advancedRetrievalDescriptionId = useId();

  /**
   * 脏是分组的：每组各报各的，这里只管「有没有任何一组脏」。用 key 记账，
   * 否则一组报 false 会把另一组刚报的 true 抹掉。
   */
  const [dirtyGroups, setDirtyGroups] = useState<Record<string, boolean>>({});
  const reportDirty = useCallback((key: string, dirty: boolean) => {
    setDirtyGroups((prev) => (prev[key] === dirty ? prev : { ...prev, [key]: dirty }));
  }, []);
  const anyDirty = Object.values(dirtyGroups).some(Boolean);
  const groupDirty = (id: SettingsEntry) => {
    if (id === 'knowledge') return ['embedding', 'reranker', 'agentic', 'semantic'].some(key => dirtyGroups[key]);
    return dirtyGroups[id] || Object.keys(dirtyGroups).some(key => key.startsWith(id + '/') && dirtyGroups[key]);
  };
  useEffect(() => {
    onDirtyChange?.(anyDirty);
  }, [anyDirty, onDirtyChange]);

  const openAgents = onNavigateSection ? () => onNavigateSection('agents') : undefined;

  const renderPluginSettings = (owner: SettingsEntry, autoSave: boolean, showHeader = true) => ({ plugin, slot }: PluginSlotContribution) => (
    plugin.settingsSchema ? (
      <section aria-label={`${plugin.name} · ${slot.title}`} className="rounded-card border border-line bg-surface px-4 py-3">
        {showHeader ? (
          <header className="mb-2">
            <h3 className="text-ui font-semibold text-ink">{slot.title}</h3>
            <p className="mt-1 text-meta text-ink-3">{plugin.name}</p>
          </header>
        ) : null}
        <PluginSettingsForm
          pluginId={plugin.id}
          pluginName={plugin.name}
          schema={plugin.settingsSchema}
          autoSave={autoSave}
          onDirtyChange={dirty => reportDirty([owner, plugin.id, slot.id].join('/'), dirty)}
          discardToken={discardToken}
        />
      </section>
    ) : null
  );

  const renderNavButton = (row: { id: SettingsEntry; label: string }) => (
    <button
      key={row.id}
      type="button"
      aria-label={row.label}
      aria-pressed={group === row.id}
      aria-description={groupDirty(row.id) ? '有未保存的修改' : undefined}
      title={groupDirty(row.id) ? row.label + ' · 未保存' : row.label}
      onClick={() => selectGroup(row.id)}
      className={
        'flex h-9 w-full items-center rounded-control px-3 text-left text-ui font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ' +
        (group === row.id
          ? 'bg-accent-tint font-medium text-accent-ink'
          : 'text-ink-2 hover:bg-hover hover:text-ink')
      }
    >
      <span className="truncate">{row.label}</span>
      {groupDirty(row.id) && <span aria-hidden className="ml-auto size-2 shrink-0 rounded-full bg-orange" />}
    </button>
  );

  const groupContent = (selectedGroup: SettingsEntry) => selectedGroup.startsWith('plugin:') ? (
    <div className="flex flex-col">
      <div data-settings-plugin-frame className="h-[min(78vh,820px)] min-h-[420px]">
        <PluginPageHost section={selectedGroup as WorkspaceSection} projectId={projectId} />
      </div>
      <PluginSlotHost
        slot="settings.section"
        pluginId={selectedGroup.split(':')[1] ?? ''}
        projectId={projectId}
        className="mt-4 shrink-0 border-t border-line-soft pt-4"
        renderSettings={renderPluginSettings(selectedGroup, true, false)}
      />
    </div>
  ) : selectedGroup === 'connection' ? (
    <SettingsPanel
      projectId={projectId}
      onClose={onClose}
      embedded
      onDirtyChange={(dirty) => reportDirty('connection', dirty)}
      discardToken={discardToken}
      onOpenAgents={openAgents}
    />
  ) : selectedGroup === 'knowledge' ? (
    <CapabilityGate feature="retrieval.local_rag">
      <div className="space-y-6" data-testid="knowledge-settings">
        <p
          data-testid="knowledge-scope-note"
          className="rounded-control border border-line-soft bg-inset/40 px-3 py-2 text-meta text-ink-2"
        >
          检索方式、模型和工具选择适用于<strong>所有项目</strong>。查看索引和试搜时只使用<strong>当前项目</strong>的内容。
        </p>
        <RetrievalGroup projectId={projectId} />
        <Disclosure
          className="border-t border-line pt-4"
          isExpanded={advancedRetrievalOpen}
          onExpandedChange={(open) => {
            setAdvancedRetrievalOpen(open);
            if (open) setAdvancedRetrievalMounted(true);
          }}
        >
          <Disclosure.Heading>
            <Disclosure.Trigger
              aria-describedby={advancedRetrievalDescriptionId}
              className="flex w-full cursor-pointer items-center justify-between rounded-control px-2 py-2 text-left text-ui font-medium text-ink-2 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              高级检索设置
              <Disclosure.Indicator />
            </Disclosure.Trigger>
          </Disclosure.Heading>
          <p id={advancedRetrievalDescriptionId} className="sr-only">
            按意思查找、结果排序、AI 检索与工具选择
          </p>
          <Disclosure.Content>
            {advancedRetrievalMounted ? (
              <Disclosure.Body className="mt-5">
                <div hidden={!advancedRetrievalOpen} className="space-y-8">
                  <ProviderGroup
                    projectId={projectId}
                    kind="embedding"
                    active={visible && group === 'knowledge' && advancedRetrievalOpen}
                    onDirtyChange={(dirty) => reportDirty('embedding', dirty)}
                    discardToken={discardToken}
                  />
                  <ProviderGroup
                    projectId={projectId}
                    kind="reranker"
                    active={visible && group === 'knowledge' && advancedRetrievalOpen}
                    onDirtyChange={(dirty) => reportDirty('reranker', dirty)}
                    discardToken={discardToken}
                  />
                  <AgenticGroup
                    projectId={projectId}
                    active={visible && group === 'knowledge' && advancedRetrievalOpen}
                    onDirtyChange={(dirty) => reportDirty('agentic', dirty)}
                    discardToken={discardToken}
                  />
                  <div className="border-t border-line pt-6">
                    <SemanticRoutingGroup
                      projectId={projectId}
                      onDirtyChange={(dirty) => reportDirty('semantic', dirty)}
                      discardToken={discardToken}
                      onOpenConnection={() => selectGroup('connection')}
                    />
                  </div>
                </div>
              </Disclosure.Body>
            ) : null}
          </Disclosure.Content>
        </Disclosure>
      </div>
    </CapabilityGate>
  ) : selectedGroup === 'integrations' ? (
    <SettingsIntegrationsGroup
      projectId={projectId}
      onDirtyChange={(dirty) => reportDirty('integrations', dirty)}
      discardToken={discardToken}
    />
  ) : selectedGroup === 'agent' ? (
    <DefaultAgentQuickCard projectId={projectId} onOpenAgents={openAgents} />
  ) : selectedGroup === 'skills' ? (
    <SkillsSettingsPanel projectId={projectId} />
  ) : selectedGroup === 'project' ? (
    <div className="space-y-8">
      <ProjectGroup
        projectId={projectId}
        onDirtyChange={(dirty) => reportDirty('project', dirty)}
        discardToken={discardToken}
        onProjectDeleted={() => { if (onSwitchProject) onSwitchProject('default'); else onClose(); }}
      />
      <div className="border-t border-line pt-6">
        <WorkspacePanel projectId={projectId} onSwitchProject={onSwitchProject} />
      </div>
    </div>
  ) : selectedGroup === 'plugins' ? (
    <>
      <PluginSlotHost
        slot="settings.section"
        projectId={projectId}
        excludePluginIds={pluginPages.map((page) => page.pluginId)}
        className="mb-6 space-y-3"
        renderSettings={renderPluginSettings(selectedGroup, false)}
      />
      <PluginsSettingsPanel onDirtyChange={dirty => reportDirty('plugins', dirty)} discardToken={discardToken} />
    </>
  ) : selectedGroup === 'about' ? (
    <AboutPanel />
  ) : (
    <AppearanceGroup />
  );

  return (
    <section
      aria-label="设置"
      data-testid="settings-page"
      aria-hidden={visible ? undefined : true}
      tabIndex={-1}
      ref={ref}
      data-layout="figma-settings"
      data-theme-frame="theme-v2-canvas"
      className="@container flex h-full min-h-0 w-full min-w-0 flex-col overflow-hidden bg-surface text-ui"
    >
      <div className="mx-auto flex h-full min-h-0 w-full max-w-[1160px] flex-col gap-3 px-4 pt-3 @3xl:gap-5 @3xl:px-6 @3xl:pt-5">
        <header className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-line-soft pb-3">
          <h1 className="text-display font-semibold tracking-tight">设置</h1>
          {anyDirty && <span className="text-meta text-orange">有未保存的修改</span>}
          <Button className="ml-auto h-8 shrink-0 rounded-control! bg-field px-3.5 text-ui text-ink-2 shadow-none hover:bg-hover" size="sm" variant="quiet" onClick={onClose}>
            返回工作区
          </Button>
        </header>
        <div className="flex min-h-0 flex-1 flex-col gap-4 @3xl:flex-row @3xl:gap-6">
          <ProjectSelect
            label="设置分组"
            value={group}
            options={mobileOptions}
            className="@3xl:hidden shrink-0"
            labelClassName="sr-only"
            triggerClassName="h-9"
            onChange={(next) => {
              if (next !== null) selectGroup(next as SettingsEntry);
            }}
          />
          <nav aria-label="设置分组" className="hidden shrink-0 overflow-y-auto border-r border-line-soft pr-4 pb-4 @3xl:block @3xl:w-[216px]">
            <label className="relative mb-4 flex items-center">
              <Search aria-hidden className="pointer-events-none absolute left-3 size-4 text-ink-3" />
              <input
                type="search" aria-label="查找设置" placeholder="查找设置"
                className={`${PROJECT_FIELD_CLASS} h-9 min-w-0 flex-1 pr-2 pl-9`}
                value={query}
                onChange={event => setQuery(event.target.value)}
                onKeyDown={event => {
                  if (event.nativeEvent.isComposing) return;
                  if (event.key === 'Escape' && query) {
                    event.preventDefault();
                    event.stopPropagation();
                    setQuery('');
                  }
                  if (event.key === 'Enter' && results.length === 1) selectGroup(results[0].id);
                }}
              />
            </label>
            {projectMatches.length > 0 && <>
              <p className="truncate px-3 pb-1 text-meta font-medium text-ink-3" title={projectName}>当前项目 · {projectName}</p>
              {projectMatches.map(renderNavButton)}
            </>}
            {globalMatches.length > 0 && <>
              <p className="mt-3 px-3 pb-1 text-meta font-medium text-ink-3">全局</p>
              {globalMatches.map(renderNavButton)}
            </>}
            {!results.length && <p role="status" className="px-3 text-ui text-ink-2">没有匹配的设置</p>}
          </nav>
          <div className="min-h-0 min-w-0 flex-1">
            {visitedGroups.filter((id) => !id.startsWith('plugin:')
              || pluginPages.some((page) => page.section === id)).map((id) => (
              <div
                key={`${projectId}:${id}`}
                hidden={id !== group}
                inert={!visible || id !== group}
                className="settings-group-scroll h-full min-h-0 overflow-auto overscroll-contain pb-6"
              >
                <div
                  data-settings-plugin-page={id.startsWith('plugin:') ? '' : undefined}
                  className="w-full bg-surface px-1 pt-1 @3xl:pr-4"
                >
                  {groupContent(id)}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
