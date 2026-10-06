import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';

import { Button } from './Button';

it('keeps the primary foreground color when applying the UI text size', () => {
  render(
    <Button variant="primary" size="sm">
      新建资料
    </Button>,
  );

  const button = screen.getByRole('button', { name: '新建资料' });
  expect(button.className.split(/\s+/)).toContain('text-canvas');
});
