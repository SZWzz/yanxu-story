import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';

import { fetchLicenseNotices, fetchLicenseText } from '../../services/licenses';
import { ThirdPartyNotices } from './ThirdPartyNotices';

vi.mock('../../services/licenses', () => ({
  fetchLicenseNotices: vi.fn(),
  fetchLicenseText: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
});

it('lists shipped notices with readable metadata and opens plaintext in a formatted modal', async () => {
  vi.mocked(fetchLicenseNotices).mockResolvedValue([
    { name: 'beautiful-ui-MIT.txt', bytes: 120 },
    { name: 'yanxu-story-frontend-third-party-notices.md', bytes: 2048 },
  ]);
  vi.mocked(fetchLicenseText).mockResolvedValue('MIT License\n\nCopyright (c) 2026 Shane Levine');
  render(<ThirdPartyNotices />);

  const list = await screen.findByTestId('third-party-list');
  const buttons = list.querySelectorAll('button');
  expect(buttons).toHaveLength(2);
  expect(buttons[0].textContent).toContain('前端第三方依赖许可清单');
  expect(buttons[0].textContent).toContain('2.0 KB');
  expect(buttons[1].textContent).toContain('beautiful-ui 许可声明');
  expect(buttons[1].textContent).toContain('MIT');
  expect(buttons[1].textContent).toContain('120 B');

  fireEvent.click(buttons[1]);
  const modal = await screen.findByTestId('license-notice-modal');
  expect((await screen.findByTestId('license-notice-plaintext')).textContent).toContain('MIT License');
  expect(modal.querySelector('a')?.getAttribute('href')).toBe('/api/licenses/beautiful-ui-MIT.txt');
  expect(screen.getByRole('button', { name: '复制全文' })).toBeTruthy();
});

it('renders markdown notices using formatted preview rather than raw markdown', async () => {
  vi.mocked(fetchLicenseNotices).mockResolvedValue([
    { name: 'yanxu-story-frontend-third-party-notices.md', bytes: 2048 },
  ]);
  vi.mocked(fetchLicenseText).mockResolvedValue('# 标题\n\n| 包 | 许可 |\n| --- | --- |\n| react | MIT |');
  render(<ThirdPartyNotices />);

  fireEvent.click(await screen.findByRole('button', { name: /前端第三方依赖许可清单/ }));
  const modal = await screen.findByTestId('license-notice-modal');
  await waitFor(() => expect(modal.querySelector('h1')?.textContent).toBe('标题'));
  expect(modal.querySelector('table')?.textContent).toContain('react');
});

it('says plainly when the distribution shipped no notices', async () => {
  vi.mocked(fetchLicenseNotices).mockResolvedValue([]);
  render(<ThirdPartyNotices />);

  expect(await screen.findByTestId('third-party-empty')).toBeTruthy();
});

it('reports a read failure without pretending the list is empty', async () => {
  vi.mocked(fetchLicenseNotices).mockRejectedValue(new Error('http 500'));
  render(<ThirdPartyNotices />);

  expect(await screen.findByText(/许可全文暂时无法读取/)).toBeTruthy();
  expect(screen.queryByTestId('third-party-empty')).toBeNull();
});
