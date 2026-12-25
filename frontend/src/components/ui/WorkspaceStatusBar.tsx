import { Folder, Hashtag, Shield } from 'iconoir-react';

export interface WorkspaceStatusBarProps {
  projectName: string;
  modeLabel?: string;
  clientVersion: string;
  harnessVersion?: string | null;
}

/**
 * Minimal bottom status bar inspired by desktop studio shells.
 * Shows only real values supplied by `/api/config` and active workspace state.
 */
export function WorkspaceStatusBar({
  projectName,
  modeLabel,
  clientVersion,
  harnessVersion,
}: WorkspaceStatusBarProps) {
  return (
    <footer
      data-testid="workspace-status-bar"
      className="flex h-7 shrink-0 items-center justify-between gap-3 border-t border-line-soft bg-surface px-3 text-meta text-ink-3"
    >
      <div className="flex min-w-0 items-center gap-2">
        <span className="inline-flex min-w-0 items-center gap-1 text-ink-2">
          <Folder className="size-3 shrink-0 text-ink-3" aria-hidden />
          <span className="truncate">{projectName}</span>
        </span>
        {modeLabel ? (
          <>
            <span aria-hidden className="hidden h-3 w-px bg-line-soft sm:inline-block" />
            <span className="hidden items-center gap-1 sm:inline-flex">
              <Shield className="size-3 shrink-0" aria-hidden />
              <span>{modeLabel}</span>
            </span>
          </>
        ) : null}
      </div>
      <div className="flex shrink-0 items-center gap-2 numeric">
        <span className="inline-flex items-center gap-1">
          <Hashtag className="size-3 shrink-0" aria-hidden />
          <span>客户端 <span className="font-mono">v{clientVersion}</span></span>
        </span>
        {harnessVersion ? (
          <>
            <span aria-hidden className="hidden h-3 w-px bg-line-soft sm:inline-block" />
            <span className="hidden items-center gap-1 sm:inline-flex">
              <Hashtag className="size-3 shrink-0" aria-hidden />
              <span>Harness <span className="font-mono">v{harnessVersion}</span></span>
            </span>
          </>
        ) : null}
      </div>
    </footer>
  );
}
