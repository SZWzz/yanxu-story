import type { AgentWorkflowPreset } from '../features/agent/workflowPresets';

export function WorkflowStarterIcon({ workflow }: { workflow: AgentWorkflowPreset['id'] }) {
  const iconClassName = 'size-[18px]';
  const sharedProps = {
    'aria-hidden': true as const,
    className: iconClassName,
    fill: 'none',
    stroke: 'currentColor',
    strokeLinecap: 'round' as const,
    strokeLinejoin: 'round' as const,
    strokeWidth: 1.7,
    viewBox: '0 0 24 24',
  };

  if (workflow === 'continue_chapter') {
    return (
      <svg {...sharedProps}>
        <path d="M12 6.5c-1.6-1.05-3.6-1.5-6-1.5v12c2.4 0 4.4.45 6 1.5m0-12c1.6-1.05 3.6-1.5 6-1.5v12c-2.4 0-4.4.45-6 1.5m0-12v12" />
        <path d="M8.5 9h1.25M14.25 9h1.25M8.5 12h1.25M14.25 12h1.25" />
      </svg>
    );
  }

  if (workflow === 'continuity_check') {
    return (
      <svg {...sharedProps}>
        <path d="M6.5 4.75h8l3 3v3" />
        <path d="M14.5 4.75v3h3" />
        <path d="M8.5 11h4M8.5 14h3" />
        <circle cx="16.5" cy="16.5" r="4" />
        <path d="m14.9 16.5 1.1 1.1 2.15-2.2" />
      </svg>
    );
  }

  return (
    <svg {...sharedProps}>
      <path d="M6.5 4.75h8l3 3v3" />
      <path d="M14.5 4.75v3h3" />
      <path d="M8.5 11h4M8.5 14h2" />
      <circle cx="16.5" cy="16.5" r="4" />
      <path d="M16.5 14.75v3.5M14.75 16.5h3.5" />
    </svg>
  );
}

export const STARTER_ICON_TONE: Record<AgentWorkflowPreset['id'], string> = {
  continue_chapter: 'bg-accent-tint text-accent-ink',
  continuity_check: 'bg-orange-tint text-orange',
  canon_completion: 'bg-green-tint text-green',
};
