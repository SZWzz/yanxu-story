import { type ClassValue, clsx } from 'clsx';
import { extendTailwindMerge } from 'tailwind-merge';

const twMerge = extendTailwindMerge({
  extend: {
    theme: {
      // Tailwind Merge otherwise treats these text-prefixed font-size tokens as
      // text colors and can drop a Button variant's foreground color.
      text: ['display', 'title', 'body', 'manuscript', 'ui', 'meta'],
    },
  },
});

/**
 * Equivalent to beautiful-ui `lib/utils.ts` @ ff0f74d62d8be9d89bcb735b3632e31a6ccf88dc
 * (MIT — see docs/licenses/yanxu-story-frontend-third-party-notices.md), kept as the single
 * className joiner every ported primitive imports.
 *
 * `clsx` picks the classes that are on, `twMerge` drops the earlier member of a Tailwind
 * conflict pair, so a caller passing `className="p-0"` to a component that ships `p-3`
 * gets `p-0` instead of both and whatever CSS order decides.
 */
export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}
