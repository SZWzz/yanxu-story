import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';

import { buttonVariants, Button } from './Button';

it('keeps the primary foreground color when applying the UI text size', () => {
  render(
    <Button variant="primary" size="sm">
      新建资料
    </Button>,
  );

  const button = screen.getByRole('button', { name: '新建资料' });
  expect(button.className.split(/\s+/)).toContain('text-canvas');
});

it('keeps button heights strictly monotonic on the fixed scale (xs < sm < md)', () => {
  expect(buttonVariants({ size: 'xs' })).toMatch(/\bh-6\b/);
  expect(buttonVariants({ size: 'sm' })).toMatch(/\bh-7\b/);
  expect(buttonVariants({ size: 'md' })).toMatch(/\bh-8\b/);
  expect(buttonVariants({ variant: 'accent' })).not.toContain('rgba(');
});
