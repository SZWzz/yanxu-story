import { afterEach } from 'vitest';
import { cleanup } from '@testing-library/react';

// Without this every test's render stays mounted and role queries match several
// elements, which reads as a component bug but is a harness gap.
afterEach(() => {
  cleanup();
});

// jsdom has no ResizeObserver and the shell measures its own container with it.
// Assigned directly rather than via vi.stubGlobal, because a test that calls
// unstubAllGlobals() in its own afterEach would otherwise strip this away and
// every later test in that file would crash.
if (typeof globalThis.ResizeObserver === 'undefined') {
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  globalThis.ResizeObserver = ResizeObserverStub as unknown as typeof ResizeObserver;
}

