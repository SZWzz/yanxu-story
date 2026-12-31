import { useDocumentsStore } from '../state/documents';

/**
 * 写正文前必须穿过的正文所有权检查（B01）。任何写回动作（候选修订、历史版本写回等）
 * 都不能覆盖作者尚未保存或尚未结算的本地正文；目标文稿没打开时返回 null，调用方仍会
 * 重新读取服务端版本并做乐观并发校验。
 */
export function documentWriteBlockers(
  path: string | null | undefined,
  actionLabel = '候选修订',
): string | null {
  if (!path) return null;
  const state = useDocumentsStore.getState();
  const document = state.openDocuments.find((item) => item.path === path);
  if (!document) return null;
  if (document.dirty) {
    return `章节正文有未保存的修改。请先保存或放弃这些修改，再应用${actionLabel}。`;
  }
  const phase = state.saveStates[document.documentId]?.phase;
  if (phase === 'saving' || phase === 'retrying') {
    return `章节正文正在保存。请稍后再应用${actionLabel}。`;
  }
  if (phase === 'unknown') {
    return `章节正文的保存结果尚未确认。请先核对正文版本，再应用${actionLabel}。`;
  }
  if (phase === 'blocked') {
    return `章节正文有多个版本。请先选择要保留的版本，再应用${actionLabel}。`;
  }
  if (state.syncHolds[document.documentId]) {
    return `章节正文的资料同步尚未完成。请先恢复同步，再应用${actionLabel}。`;
  }
  return null;
}
