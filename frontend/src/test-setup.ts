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

// React Aria uses the browser's CSS.escape when building selectors. jsdom does not
// currently expose it, so provide the small CSSOM-compatible implementation tests need.
if (typeof globalThis.CSS === 'undefined') {
  globalThis.CSS = {} as typeof CSS;
}
if (typeof globalThis.CSS.escape !== 'function') {
  globalThis.CSS.escape = (value: string) => {
    const input = String(value);
    const firstCodeUnit = input.charCodeAt(0);
    let escaped = '';

    for (let index = 0; index < input.length; index += 1) {
      const codeUnit = input.charCodeAt(index);
      if (codeUnit === 0) {
        escaped += '\uFFFD';
      } else if (
        (codeUnit >= 1 && codeUnit <= 31)
        || codeUnit === 127
        || (index === 0 && codeUnit >= 48 && codeUnit <= 57)
        || (index === 1 && codeUnit >= 48 && codeUnit <= 57 && firstCodeUnit === 45)
      ) {
        escaped += `\\${codeUnit.toString(16)} `;
      } else if (index === 0 && codeUnit === 45 && input.length === 1) {
        escaped += `\\${input.charAt(index)}`;
      } else if (
        codeUnit >= 128
        || codeUnit === 45
        || codeUnit === 95
        || (codeUnit >= 48 && codeUnit <= 57)
        || (codeUnit >= 65 && codeUnit <= 90)
        || (codeUnit >= 97 && codeUnit <= 122)
      ) {
        escaped += input.charAt(index);
      } else {
        escaped += `\\${input.charAt(index)}`;
      }
    }

    return escaped;
  };
}

