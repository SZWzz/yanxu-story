import { useEffect, useId, useState } from 'react';

import { CapabilityGate } from '../../components/licensing/CapabilityNotice';
import { SegmentedControl } from '../../components/ui/SegmentedControl';
import { McpSettingsPanel } from './McpSettingsPanel';
import { WebSearchSettingsPanel } from './WebSearchSettingsPanel';

const INTEGRATION_SECTIONS = ['search', 'tools'] as const;
type IntegrationSection = typeof INTEGRATION_SECTIONS[number];
const INTEGRATION_LABELS: Record<IntegrationSection, string> = {
  search: '网页搜索',
  tools: '外部工具（MCP）',
};

export function SettingsIntegrationsGroup({
  projectId,
  onDirtyChange,
  discardToken,
}: {
  projectId: string;
  onDirtyChange?: (dirty: boolean) => void;
  discardToken?: number;
}) {
  const sectionId = useId();
  const [section, setSection] = useState<IntegrationSection>('search');
  const [visited, setVisited] = useState<IntegrationSection[]>(['search']);
  const [searchDirty, setSearchDirty] = useState(false);
  const [toolsDirty, setToolsDirty] = useState(false);
  const dirty = searchDirty || toolsDirty;
  useEffect(() => { onDirtyChange?.(dirty); }, [dirty, onDirtyChange]);

  return (
    <section aria-label="网页搜索与外部工具" data-testid="integrations-settings" className="flex w-full flex-col text-ui">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <SegmentedControl
          ariaLabel="外部连接分类"
          idPrefix={sectionId}
          options={INTEGRATION_SECTIONS}
          labels={INTEGRATION_LABELS}
          value={section}
          onChange={(next) => {
            setSection(next);
            setVisited((current) => current.includes(next) ? current : [...current, next]);
          }}
          className="h-11 max-w-full sm:h-9"
        />
        <span className="text-meta text-ink-3" data-testid="integrations-scope-note">
          所有项目共用搜索和外部工具服务。你可以为每个项目单独选择允许使用的工具。
        </span>
      </div>
      <div
        role="tabpanel"
        id={`${sectionId}-panel-search`}
        aria-labelledby={`${sectionId}-tab-search`}
        hidden={section !== 'search'}
        inert={section !== 'search'}
        tabIndex={0}
      >
        <WebSearchSettingsPanel onDirtyChange={setSearchDirty} discardToken={discardToken} />
      </div>
      <div
        role="tabpanel"
        id={`${sectionId}-panel-tools`}
        aria-labelledby={`${sectionId}-tab-tools`}
        hidden={section !== 'tools'}
        inert={section !== 'tools'}
        tabIndex={0}
      >
        {visited.includes('tools') ? (
          <CapabilityGate feature="tools.mcp">
            <McpSettingsPanel projectId={projectId} onDirtyChange={setToolsDirty} discardToken={discardToken} />
          </CapabilityGate>
        ) : null}
      </div>
    </section>
  );
}
