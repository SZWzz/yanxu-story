import { useId, useState } from 'react';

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
          搜索与工具服务全局生效；工具授权按当前项目独立配置。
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
        <WebSearchSettingsPanel onDirtyChange={onDirtyChange} discardToken={discardToken} />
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
            <McpSettingsPanel key={projectId} projectId={projectId} />
          </CapabilityGate>
        ) : null}
      </div>
    </section>
  );
}
