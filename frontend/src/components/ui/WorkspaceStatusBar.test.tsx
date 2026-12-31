import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';

import { WorkspaceStatusBar } from './WorkspaceStatusBar';

it('分别标明应用和 AI 助手的版本，没有助手版本时不显示该项', () => {
  const props = { projectName: '云上', clientVersion: '1.0' };
  const { rerender } = render(<WorkspaceStatusBar {...props} harnessVersion="2.3" />);
  const bar = screen.getByTestId('workspace-status-bar');
  expect(bar.textContent).toContain('应用 v1.0');
  expect(bar.textContent).toContain('AI 助手 v2.3');
  rerender(<WorkspaceStatusBar {...props} harnessVersion={null} />);
  expect(bar.textContent).not.toContain('AI 助手');
});
