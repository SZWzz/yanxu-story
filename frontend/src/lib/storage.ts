export function safeLocalStorage(): Storage | null {
  try {
    return typeof window !== 'undefined' ? window.localStorage : globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

export function readStorageString(key: string): string | null {
  try {
    return safeLocalStorage()?.getItem(key) ?? null;
  } catch {
    return null;
  }
}

export function writeStorageString(key: string, value: string): void {
  try {
    safeLocalStorage()?.setItem(key, value);
  } catch {
    // 浏览器无痕模式或配额已满时不抛异常打断主流程。
  }
}

export function removeStorageItem(key: string): void {
  try {
    safeLocalStorage()?.removeItem(key);
  } catch {
    // 清理失败不阻断交互。
  }
}

export function readStorageJson<T>(key: string): T | null {
  const raw = readStorageString(key);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as T;
  } catch {
    return null;
  }
}

export function writeStorageJson(key: string, value: unknown): void {
  try {
    writeStorageString(key, JSON.stringify(value));
  } catch {
    // ignore
  }
}
