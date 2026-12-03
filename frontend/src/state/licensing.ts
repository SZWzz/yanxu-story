import { create } from 'zustand';

import { fetchLicense, type LicenseStatus } from '../services/license';

/**
 * 本机授权状态（P1-T04）。
 *
 * 关键约定：**闸门关着时，前端不得把任何入口显示成"已锁定"** —— 那会让免费档看起来
 * 像坏了。`enforced` 来自 `/api/config` 的 `licenseEnforced` 字段；只有它为真才去读 `/api/license`，
 * 也才允许 `useCapability` 返回 false。
 */
interface LicensingState {
  enforced: boolean;
  loaded: boolean;
  status: LicenseStatus | null;
  /** 读取失败的人话原因；与"没授权"分开。 */
  error: string;
  hydrate: (enforced: boolean) => Promise<void>;
  reload: () => Promise<void>;
}

export const useLicensingStore = create<LicensingState>((set, get) => ({
  enforced: false,
  loaded: false,
  status: null,
  error: '',
  hydrate: async (enforced) => {
    if (!enforced) {
      set({ enforced: false, loaded: true, status: null, error: '' });
      return;
    }
    set({ enforced: true, error: '' });
    try {
      const status = await fetchLicense();
      set({ status, loaded: true, error: '' });
    } catch (error) {
      // 读不到授权状态 ≠ 没有授权；保留 error 让界面说清是哪一种。
      set({ status: null, loaded: true, error: (error as Error)?.message || 'unavailable' });
    }
  },
  reload: async () => {
    if (!get().enforced) {
      set({ loaded: true });
      return;
    }
    set({ error: '' });
    try {
      const status = await fetchLicense();
      set({ status, loaded: true, error: '' });
    } catch (error) {
      set({ status: null, loaded: true, error: (error as Error)?.message || 'unavailable' });
    }
  },
}));

/**
 * 某个能力今天能不能用。闸门关闭时一律可用；开启后按 license 的能力表。
 * 读取失败**按未授权处理**（与后端一致：校验不过就挡），但界面必须说清是"读取失败"
 * 而不是"没有授权/已过期"—— 前者是排障，后者是说谎。
 */
export function useCapability(feature: string): boolean {
  return useLicensingStore((state) => {
    if (!state.enforced) return true;
    if (!state.status || state.status.state !== 'active') return false;
    return state.status.features.includes(feature);
  });
}
