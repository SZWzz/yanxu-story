/** A receipt must describe exactly the items the author saw and chose. */
export function sameMaterialSelection(actual: unknown, expected: readonly string[]): boolean {
  if (!Array.isArray(actual) || actual.length !== expected.length) return false;
  const paths = new Set(actual);
  return paths.size === actual.length && expected.every((path) => paths.has(path));
}
