import {
  isExpired,
  memoryRecoveryStore,
  normalizeRecoveryRecord,
  type RecoveryRecord,
  type RecoveryStore,
} from '../domain/recovery';
import { removeStorageItem, safeLocalStorage } from '../lib/storage';

/**
 * IndexedDB binding for local draft recovery (main plan §5.1: IndexedDB 存本机恢复
 * 草稿，设置保存期限和清理入口).
 *
 * Scope is deliberately narrow: project id, document id, path, the draft text and
 * the fingerprint it forked from. No provider configuration and no credentials —
 * this store holds nothing but what an unsaved draft needs to come back.
 */

const DB_NAME = 'storyide-recovery';
const STORE_NAME = 'drafts';
const PROJECT_INDEX = 'by-project';
const DB_VERSION = 1;

const rowKey = (projectId: string, documentId: string) => `${projectId}\u0000${documentId}`;

function openDatabase(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, DB_VERSION);
    request.onupgradeneeded = () => {
      const database = request.result;
      const store = database.objectStoreNames.contains(STORE_NAME)
        ? request.transaction!.objectStore(STORE_NAME)
        : database.createObjectStore(STORE_NAME, { keyPath: 'key' });
      if (!store.indexNames.contains(PROJECT_INDEX)) {
        store.createIndex(PROJECT_INDEX, 'projectId');
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error('indexeddb open failed'));
    request.onblocked = () => reject(new Error('indexeddb blocked by another connection'));
  });
}

function completed(transaction: IDBTransaction): Promise<void> {
  return new Promise((resolve, reject) => {
    transaction.oncomplete = () => resolve();
    transaction.onerror = () => reject(transaction.error ?? new Error('indexeddb transaction failed'));
    transaction.onabort = () => reject(transaction.error ?? new Error('indexeddb transaction aborted'));
  });
}

function wrap<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error('indexeddb request failed'));
  });
}

function indexedDbRecoveryStore(): RecoveryStore {
  let pending: Promise<IDBDatabase> | null = null;
  const database = () => {
    if (!pending) {
      pending = openDatabase().catch((error) => {
        pending = null;
        throw error;
      });
    }
    return pending;
  };

  return {
    async load(projectId, documentId) {
      const db = await database();
      const transaction = db.transaction(STORE_NAME, 'readonly');
      const row = await wrap(transaction.objectStore(STORE_NAME).get(rowKey(projectId, documentId)));
      return normalizeRecoveryRecord(row);
    },

    async save(record) {
      const db = await database();
      const transaction = db.transaction(STORE_NAME, 'readwrite');
      transaction.objectStore(STORE_NAME).put({ ...record, key: rowKey(record.projectId, record.documentId) });
      await completed(transaction);
    },

    async remove(projectId, documentId) {
      const db = await database();
      const transaction = db.transaction(STORE_NAME, 'readwrite');
      transaction.objectStore(STORE_NAME).delete(rowKey(projectId, documentId));
      await completed(transaction);
    },

    async list(projectId) {
      const db = await database();
      const transaction = db.transaction(STORE_NAME, 'readonly');
      const rows = await wrap(transaction.objectStore(STORE_NAME).index(PROJECT_INDEX).getAll(projectId));
      return (rows as unknown[])
        .map((row) => normalizeRecoveryRecord(row))
        .filter((record): record is RecoveryRecord => record !== null);
    },

    async prune(nowMs = Date.now()) {
      const db = await database();
      const transaction = db.transaction(STORE_NAME, 'readwrite');
      const store = transaction.objectStore(STORE_NAME);
      const rows = (await wrap(store.getAll())) as unknown as (RecoveryRecord & { key: string })[];
      const stale = rows.filter((row) => isExpired(row.savedAt, nowMs));
      for (const row of stale) store.delete(row.key);
      await completed(transaction);
      return stale.length;
    },
  };
}

/**
 * One instance for the app. A browser that blocks IndexedDB (private mode, a
 * disabled storage partition) still gets a working session, just without
 * cross-reload recovery — the author sees the same UI and loses nothing saved.
 */
export const recoveryStore: RecoveryStore =
  typeof indexedDB === 'undefined' ? memoryRecoveryStore() : indexedDbRecoveryStore();

const plotGenerations = new Map<string, number>();
export const plotGeneration = (projectId: string) => plotGenerations.get(projectId) ?? 0;

/** 只在服务器返回同一项目的删除回执后调用。旧面板的迟到保存不能重新留下副本。 */
export async function clearDeletedPlotCache(projectId: string) {
  plotGenerations.set(projectId, plotGeneration(projectId) + 1);
  const storage = safeLocalStorage();
  const prefixes = ['storyide:plot-layout:v1:', 'storyide:plot-create:', 'storyide:plot-to-blueprint:']
    .map(prefix => prefix + '[' + JSON.stringify(projectId) + ',');
  try {
    if (storage) {
      for (let index = storage.length - 1; index >= 0; index--) {
        const key = storage.key(index);
        if (key && prefixes.some(prefix => key.startsWith(prefix))) removeStorageItem(key);
      }
    }
  } catch { /* 存储受限时仍清理恢复库。 */ }
  const records = await recoveryStore.list(projectId);
  await Promise.all(records.filter(r => r.kind === 'plot' && r.projectId === projectId)
    .map(r => recoveryStore.remove(projectId, r.documentId)));
}
