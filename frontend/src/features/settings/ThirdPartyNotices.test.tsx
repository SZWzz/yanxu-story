import { render, screen } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';

import { fetchLicenseNotices } from '../../services/licenses';
import { ThirdPartyNotices } from './ThirdPartyNotices';

vi.mock('../../services/licenses', () => ({ fetchLicenseNotices: vi.fn() }));

beforeEach(() => {
  vi.mocked(fetchLicenseNotices).mockReset();
});

it('links every shipped notice to its served text', async () => {
  vi.mocked(fetchLicenseNotices).mockResolvedValue([
    { name: 'beautiful-ui-MIT.txt', bytes: 120 },
    { name: 'harness-APACHE.md', bytes: 80 },
  ]);
  render(<ThirdPartyNotices />);

  const list = await screen.findByTestId('third-party-list');
  const links = list.querySelectorAll('a');
  expect(links).toHaveLength(2);
  expect(links[0].getAttribute('href')).toBe('/api/licenses/beautiful-ui-MIT.txt');
  expect(links[1].textContent).toBe('harness-APACHE.md');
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
