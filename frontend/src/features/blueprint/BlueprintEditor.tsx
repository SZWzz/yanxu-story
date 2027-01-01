import { useEffect, useRef, useState, type ReactNode } from 'react';

import { Button } from '../../components/ui/Button';
import { BlueprintSuggestionReview } from './BlueprintSuggestionReview';
import { BlueprintProposalDiff } from '../version/BlueprintProposalDiff';
import { newOperationId } from '../../lib/operationId';

import { useEditorDrafts, editorDraftDirty, editorDraftKey, blueprintEditorIdentity, loadEditorDraft, removeEditorDraft } from './editorDrafts';
import { useBlueprintDraftRecovery } from './useBlueprintDraftRecovery';
import { useBlueprintStore } from './state';
import {
  adoptBlueprintDraft,
  fetchBlueprintOperation,
  saveBlueprintDraft,
  type SaveDraftRequest,
} from './services';
import type { BlueprintContent, BlueprintCurrent, BlueprintDraftDetail, BlueprintReference, BookBlueprintContent } from './types';
import { BlueprintDraftShelf, draftExcerpt, needsDraftReview } from './BlueprintDraftShelf';
import { BookBlueprintFields } from './BookBlueprintFields';
import type { SuggestionStatus } from './BookSettingsPanel';
import type { OpenBookTask } from '../agent/chapterTask';
import { ChapterBlueprintFields } from './ChapterBlueprintFields';
import { BlueprintReferences } from './BlueprintReferences';
import { BlueprintContentView } from './BlueprintContentView';
import { fetchThreads } from '../../services/story';

function scopeKeyOf(current: BlueprintCurrent): string {
  return current.scope.kind === 'book' ? 'book' : `chapter:${current.scope.chapter_id}`;
}

function draftLimit(content: BlueprintContent) {
  if (content.kind === 'book' && Array.from(content.structure).length > 20000) {
    return '全书大纲超过 20,000 字，请精简后保存。';
  }
  if (content.kind === 'chapter' && content.outline.length > 64) {
    return '本章大纲超过 64 条，请精简后保存。';
  }
  if (new TextEncoder().encode(JSON.stringify(content)).byteLength > 256 * 1024) {
    return '整份蓝图超过 256 KiB，请精简后保存。';
  }
  return null;
}

interface BlueprintEditorProps {
  visible?: boolean;
  projectId: string;
  current: BlueprintCurrent;
  chapters?: readonly { id: string; title: string }[];
  actors?: readonly { id: string; name: string }[];
  onOpenStory?: (section: 'story' | 'graph') => void;
  onOpenProposalLink?: (link: string) => void;
  settlementRefreshToken?: number;
  /** 采用/冲突之后重读 current（采用版本真的变了才刷新界面）。 */
  onRefresh: () => void;
  /** 工作面把阅读内容与操作放在同一张卡；独立编辑器保持原来的嵌入方式。 */
  presentation?: { heading: string; alignment: ReactNode; onOpenOutline?: () => void; onOpenDocument?: () => void; chapterActions?: ReactNode };
  writingActions?: (material: BlueprintContent, excerpt?: string) => ReactNode;
  onOpenHistory?: () => void;
  onOpenBookTask?: OpenBookTask;
  bookSession?: string | null;
  proposalRefreshToken?: string | number;
  /** The outline and book settings share one complete, reviewable manuscript. */
  outline?: (content: BookBlueprintContent, onChange: (next: BookBlueprintContent) => void, disabled: boolean) => ReactNode;
}

export function BlueprintEditor(props: BlueprintEditorProps) {
  const { current, projectId } = props;
  const key = scopeKeyOf(current);
  if (current.project_id !== projectId) return null;
  return <ScopedBlueprintEditor key={JSON.stringify([projectId, key, Boolean(props.outline)])} {...props} />;
}

function ScopedBlueprintEditor({
  projectId, current, chapters = [], actors = [], onOpenStory, onOpenProposalLink,
  onOpenBookTask, bookSession, visible,
  settlementRefreshToken, onRefresh: refreshScope, presentation, outline, writingActions, onOpenHistory, proposalRefreshToken,
}: BlueprintEditorProps) {
  const scopeKey = scopeKeyOf(current);
  const identity = blueprintEditorIdentity(projectId, scopeKey);
  const buffer = useEditorDrafts((state) => state.buffers[editorDraftKey(identity)] ?? null);
  const recovery = useBlueprintDraftRecovery(projectId, scopeKey, buffer);
  const seed = useEditorDrafts((state) => state.seed);
  const edit = useEditorDrafts((state) => state.edit);
  const markSaving = useEditorDrafts((state) => state.markSaving);
  const markUnknown = useEditorDrafts((state) => state.markUnknown);
  const clearUnknown = useEditorDrafts((state) => state.clearUnknown);
  const clearInFlight = useEditorDrafts((state) => state.clearInFlight);
  const ack = useEditorDrafts((state) => state.ack);
  const settleAdopted = useEditorDrafts((state) => state.settleAdopted);
  const direct = Boolean(outline || (presentation && current.scope.kind === 'chapter'));
  const [more, setMore] = useState(false);
  const [discardTarget, setDiscardTarget] = useState<typeof buffer | null>(null);
  const [conflict, setConflict] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [shelfEpoch, setShelfEpoch] = useState(0);
  const [review, setReview] = useState<{ buffer: typeof buffer; current: BlueprintCurrent }>();
  const reviewing = Boolean(review && review.buffer === buffer && review.current === current);
  const [reviewBusy, setReviewBusy] = useState(false);
  const [settings, setSettings] = useState(false);
  const [pending, setPending] = useState<SuggestionStatus>();
  const quote = useBlueprintStore(state => state.bookQuote);
  const draftKey = JSON.stringify([projectId, scopeKey, bookSession, current.content_hash, current.adopted_revision_id,
    buffer?.serverDraftId, buffer?.serverRevision, buffer?.generation]);
  const clearQuote = () => useBlueprintStore.setState({ bookQuote: null });
  useEffect(() => {
    if (quote && buffer && quote.draftKey !== draftKey) clearQuote();
  }, [quote, buffer, draftKey]);
  const [checking, setChecking] = useState(false);
  const [copyNote, setCopyNote] = useState('');
  const [showOther, setShowOther] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [showEditor, setShowEditor] = useState(direct);
  const [compareTarget, setCompareTarget] = useState<BlueprintCurrent | null>(null);
  const showCompare = compareTarget === current;
  const limit = buffer?.dirty ? draftLimit(buffer.content) : null;
  const [checkedLocal, setCheckedLocal] = useState(false);
  const [localReadFailed, setLocalReadFailed] = useState(false);
  const [localAttempt, setLocalAttempt] = useState(0);
  const copyRequest = useBlueprintStore(state => state.copyRequest);
  const readingCurrent = useBlueprintStore(state => state.projectId === projectId
    && state.scopeKey === scopeKey && state.currentStatus === 'loading');
  const [threadOptions, setThreadOptions] = useState<Array<{ id: string; title: string }>>([]);
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  // A late receipt settles its original buffer, never the newly selected chapter or project.
  const onRefresh = () => { if (mounted.current) refreshScope(); };
  const isPending = (operationId: string) => useEditorDrafts.getState().read(identity)?.pendingOperationId === operationId;

  const hasPresentation = Boolean(presentation);
  useEffect(() => {
    if (!hasPresentation || current.content.kind !== 'chapter' || typeof fetchThreads !== 'function') return;
    let active = true;
    void fetchThreads(projectId, { limit: 50 })
      .then((res) => {
        if (!active || res.kind !== 'ok') return;
        setThreadOptions(res.threads.map((row) => ({ id: row.id, title: row.title })));
      })
      .catch(() => {});
    return () => { active = false; };
  }, [projectId, hasPresentation, current.content.kind]);

  // 服务端读到新的基线：本地干净时跟上，本地脏时保留作者的字（seed 自己判断）。
  useEffect(() => {
    seed(identity, {
      content: current.content,
      baseContentHash: current.content_hash,
      baseAdoptedRevisionId: current.adopted_revision_id,
      baseBookRevisionId: current.target_ref.book_revision_id,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [current.content_hash, current.adopted_revision_id, current.target_ref.book_revision_id, current.content, projectId, scopeKey]);

  const dirty = buffer ? editorDraftDirty(buffer) : false;
  const editing = showEditor && buffer !== null;
  const frozen = !checkedLocal || localReadFailed || reviewBusy || Boolean(buffer?.inFlight || buffer?.unknown);
  /** 副本基于的服务端版本已经变了：旧稿保留，但采用必须重新建立基础。 */
  const baseMoved = Boolean(buffer && (buffer.reviewRequired
    || buffer.baseContentHash !== current.content_hash
    || buffer.baseAdoptedRevisionId !== current.adopted_revision_id
    || (current.scope.kind === 'chapter' && buffer.baseBookRevisionId !== undefined
      && buffer.baseBookRevisionId !== current.target_ref.book_revision_id)));
  const saved = !dirty && Boolean(buffer?.serverDraftId);
  const canAdopt = saved && !frozen && !baseMoved && !readingCurrent;

  const rebaseToCurrent = () => {
    if (!buffer || frozen) return;
    // 作者的文字原样保留，只把基础换成服务端当前版本：保存时会写成**新的** manual 草稿。
    seed(identity, {
      content: buffer.content,
      baseContent: current.content,
      baseContentHash: current.content_hash,
      baseAdoptedRevisionId: current.adopted_revision_id,
      baseBookRevisionId: current.target_ref.book_revision_id,
    }, { replace: true });
    setCompareTarget(null);
    setConflict(false);
    setMessage('已保留你的文字。保存后会以最新蓝图为基础另存为新草稿。');
  };

  const changeContent = (next: BlueprintContent) => {
    if (frozen) return;
    setMessage(null);
    setCopyNote('');
    edit(identity, next);
  };

  // 打开时先看本地有没有未保存的工作副本。本地干净才恢复；作者已经动过就不抢。
  useEffect(() => {
    let active = true;
    void loadEditorDraft(identity)
      .then((local) => {
        if (!active || !local) return;
        const state = useEditorDrafts.getState();
        const existing = state.read(identity);
        if (existing && (editorDraftDirty(existing) || existing.inFlight || existing.unknown || existing.serverDraftId)) return;
        state.seed(identity, {
          content: local.content,
          baseContent: local.pending?.adopting ? local.content : local.baseContent ?? current.content,
          baseContentHash: local.baseFingerprint ?? current.content_hash,
          baseAdoptedRevisionId: local.baseAdoptedRevisionId === undefined ? current.adopted_revision_id : local.baseAdoptedRevisionId,
          baseBookRevisionId: local.baseBookRevisionId === undefined ? current.target_ref.book_revision_id : local.baseBookRevisionId,
          reviewRequired: local.reviewRequired || !local.baseFingerprint,
          pendingOperationId: local.pending?.operationId,
          serverDraftId: local.pending?.draftId ?? local.serverDraftId,
          serverRevision: local.pending?.revision ?? local.serverRevision,
          serverContentHash: local.pending?.contentHash ?? local.serverContentHash,
        }, { replace: true });
        setShowEditor(true);
        if (local.pending) {
          setMessage(null);
          return;
        }
        setMessage(local.baseFingerprint === current.content_hash
          ? '已恢复你上次未保存的蓝图草稿。'
          : '本地有一份与当前蓝图版本不同的未保存稿；已保留，请比较后再保存或放弃。');
      })
      .catch(() => {
        if (!active) return;
        setLocalReadFailed(true);
        setMessage('暂时无法读取本机草稿。请留意上次未保存的改动。');
      })
      .finally(() => { if (active) setCheckedLocal(true); });
    return () => { active = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, scopeKey, localAttempt]);

  // The server baseline and local recovery must both be known before accepting
  // a proposal. The version page keeps its original, including on conflicts.
  useEffect(() => {
    if (!checkedLocal || readingCurrent || !copyRequest
      || copyRequest.projectId !== projectId || copyRequest.scopeKey !== scopeKey) return;
    const workspace = useBlueprintStore.getState();
    if (workspace.copyRequest !== copyRequest) return;
    workspace.clearCopyRequest();
    const target = blueprintEditorIdentity(projectId, scopeKey);
    const drafts = useEditorDrafts.getState();
    const prior = drafts.read(target);
    const source = copyRequest.basis?.source === 'history' ? '历史版本' : '提案';
    if (localReadFailed || copyRequest.content.kind !== current.content.kind) {
      setMessage('未复制' + source + '。暂时无法核对本机草稿或蓝图，请刷新后再试。');
      return;
    }
    if (prior && (prior.dirty || prior.inFlight || prior.unknown)) {
      setMessage('未复制' + source + '。已保留你的草稿，请先保存或核对，再从版本管理打开。');
      return;
    }
    drafts.seed(target, {
      content: copyRequest.content,
      baseContent: current.content,
      baseContentHash: current.content_hash,
      baseAdoptedRevisionId: current.adopted_revision_id,
      baseBookRevisionId: current.target_ref.book_revision_id,
      ...copyRequest.basis,
    }, { replace: true });
    setCompareTarget(null);
    setConflict(false);
    if (direct) setShowEditor(true);
    setMessage(source === '历史版本' ? '已将历史版本复制到本机草稿。核对并采用后才会更新蓝图。'
      : '已将提案复制到本机草稿，原提案仍在版本管理中。');
  }, [checkedLocal, readingCurrent, copyRequest, current, projectId, scopeKey, direct, localReadFailed]);

  const chooseDraft = (draft: BlueprintDraftDetail) => {
    const existing = useEditorDrafts.getState().read(identity);
    if (!checkedLocal || localReadFailed || (existing && (editorDraftDirty(existing) || existing.inFlight || existing.unknown))) return;
    seed(identity, {
      content: draft.content,
      baseContentHash: draft.base_content_hash,
      baseAdoptedRevisionId: draft.base_adopted_revision_id,
      baseBookRevisionId: draft.base_book_revision_id,
      serverDraftId: draft.id,
      serverRevision: draft.revision,
      serverContentHash: draft.content_hash,
      reviewRequired: needsDraftReview(draft, current),
    }, { replace: true });
    setCompareTarget(null);
    setConflict(false);
    setMessage(null);
    setShowEditor(true);
  };

  const returnToReading = () => {
    if (!buffer || frozen) return;
    // Switching to reading never clears an unsaved manuscript.
    if (!dirty) seed(identity, {
      content: current.content, baseContentHash: current.content_hash,
      baseAdoptedRevisionId: current.adopted_revision_id, baseBookRevisionId: current.target_ref.book_revision_id,
    }, { replace: true });
    setShowEditor(false);
    setReview(undefined);
    setCompareTarget(null);
    setMore(false);
    setMessage(null);
  };

  const confirmDiscard = () => {
    if (!buffer || discardTarget !== buffer || frozen || useEditorDrafts.getState().read(identity) !== buffer) return;
    seed(identity, buffer.serverDraftId
      ? { ...buffer, content: buffer.baseContent }
      : { content: current.content, baseContentHash: current.content_hash,
        baseAdoptedRevisionId: current.adopted_revision_id, baseBookRevisionId: current.target_ref.book_revision_id },
    { replace: true });
    setDiscardTarget(null);
    setReview(undefined);
    setCompareTarget(null);
    setConflict(false);
    setMessage(null);
    void removeEditorDraft(identity).catch(() => setMessage('本机恢复稿未能删除，重新打开时请核对。'));
  };

  const copyText = async () => {
    if (!buffer) return;
    try {
      await navigator.clipboard.writeText(JSON.stringify(buffer.content, null, 2));
      setCopyNote('已复制整份草稿。');
    } catch {
      setCopyNote('无法访问剪贴板，请选中文字手动复制。');
    }
  };

  const startEditing = () => {
    seed(identity, {
      content: buffer?.content ?? current.content,
      baseContentHash: buffer?.baseContentHash ?? current.content_hash,
      baseAdoptedRevisionId: buffer?.baseAdoptedRevisionId ?? current.adopted_revision_id,
      baseBookRevisionId: current.target_ref.book_revision_id,
      serverDraftId: buffer?.serverDraftId ?? null,
      serverRevision: buffer?.serverRevision ?? null,
      serverContentHash: buffer?.serverContentHash ?? null,
    });
    setMessage(null);
    setShowEditor(true);
  };

  const removeMissingReference = (reference: BlueprintReference) => {
    if (!editing || !buffer || frozen || reference.kind !== 'entity') return;
    const references = buffer.content.references.filter(
      (row) => row.kind !== reference.kind || row.id !== reference.id,
    );
    if (references.length === buffer.content.references.length) return;
    edit(identity, { ...buffer.content, references } as BlueprintContent);
    setMessage('已从本地草稿移除找不到的资料引用。保存后，点「核对并采用」才会更新当前蓝图。');
  };

  const save = async (adoptAfterSave = false, asCopy = false) => {
    if (!buffer || frozen || readingCurrent || limit || baseMoved || (adoptAfterSave && !reviewing)
      || useEditorDrafts.getState().read(identity) !== buffer) return;
    if (asCopy) {
      // Detach before writing, so even a lost receipt is reconciled as a new draft.
      seed(identity, { content: buffer.content, baseContent: current.content, baseContentHash: current.content_hash,
        baseAdoptedRevisionId: current.adopted_revision_id, baseBookRevisionId: current.target_ref.book_revision_id },
      { replace: true });
    }
    if (buffer.unknown) {
      setMessage('上一次保存的结果还未确认；先核对，不要重复提交。');
      return;
    }
    const sentGeneration = asCopy ? 0 : buffer.generation;
    setConflict(false);
    const operationId = newOperationId();
    markSaving(identity, operationId);
    setMessage(null);
    const request: SaveDraftRequest = {
      scope_key: scopeKey,
      content: buffer.content,
      operation_id: operationId,
      base_content_hash: buffer.baseContentHash,
      base_adopted_revision_id: buffer.baseAdoptedRevisionId,
      base_book_revision_id: current.target_ref.book_revision_id,
      draft_id: asCopy ? null : buffer.serverDraftId,
      expected_draft_revision: asCopy ? null : buffer.serverRevision,
    };
    const result = await saveBlueprintDraft(projectId, request);
    if (!isPending(operationId)) return;
    if (result.kind === 'ok') {
      const settled = ack(identity, sentGeneration, {
        draftId: result.value.draft_id,
        revision: result.value.revision,
        contentHash: result.value.content_hash,
        baseContentHash: result.value.base_content_hash,
      });
      if (settled) void removeEditorDraft(identity).catch(() => {});
      if (adoptAfterSave && settled) {
        const adoptOpId = newOperationId();
        markSaving(identity, adoptOpId);
        const adopted = await adoptBlueprintDraft(projectId, {
          draft_id: result.value.draft_id,
          expected_draft_revision: result.value.revision,
          expected_current_hash: current.content_hash,
          expected_adopted_revision_id: current.adopted_revision_id,
          operation_id: adoptOpId,
        });
        if (!isPending(adoptOpId)) return;
        if (!mounted.current && adopted.kind !== 'unknown') void removeEditorDraft(identity).catch(() => {});
        if (adopted.kind === 'ok' && adopted.value.scope_key === scopeKey && adopted.value.content_hash === result.value.content_hash) {
          settleAdopted(identity, {
            draftId: adopted.value.adopted_from_draft_id ?? result.value.draft_id,
            revision: result.value.revision,
            contentHash: adopted.value.content_hash,
            baseContentHash: adopted.value.content_hash,
            adoptedRevisionId: adopted.value.revision_id,
          });
          setShowEditor(direct);
          setMessage('已保存并采用新版蓝图。正文和章节状态保持不变。');
          onRefresh();
          return;
        }
        if (adopted.kind === 'unknown' || adopted.kind === 'ok') {
          markUnknown(identity, adoptOpId);
          setMessage(null);
          return;
        }
        clearInFlight(identity);
        if (adopted.kind === 'conflict') {
          setMessage(`蓝图草稿已保存，但未能采用。${adopted.message}`);
          onRefresh();
          return;
        }
        setMessage(adopted.kind === 'refused'
          ? `蓝图草稿已保存，但未能采用。${adopted.message}`
          : adopted.kind === 'unauthorized'
            ? '蓝图草稿已保存，但需要登录才能采用蓝图。'
            : '草稿已保存，但现在无法打开。请检查草稿是否还在，以及你是否有权查看。');
        return;
      }
      setMessage(settled ? null : '上一版已保存。你刚才又改了内容，还需要再保存一次。');
      return;
    }
    if (result.kind === 'unknown') {
      markUnknown(identity, operationId);
      setMessage(null);
      return;
    }
    if (result.kind === 'conflict') {
      clearInFlight(identity);
      setConflict(Boolean(buffer.serverDraftId));
      if (result.code !== 'draft_conflict') onRefresh();
      setMessage(`未能保存。${result.message}（你的修改还在本机）`);
      return;
    }
    setMessage(result.kind === 'refused'
      ? `未能保存。${result.message}`
      : result.kind === 'unauthorized'
        ? '需要登录才能保存蓝图。'
        : '蓝图草稿不存在或不可见。');
    clearInFlight(identity);
  };

  const adopt = async () => {
    if (!canAdopt || !reviewing || !buffer?.serverDraftId || !buffer.serverRevision
      || useEditorDrafts.getState().read(identity) !== buffer) return;
    const operationId = newOperationId();
    markSaving(identity, operationId);
    setMessage(null);
    const result = await adoptBlueprintDraft(projectId, {
      draft_id: buffer.serverDraftId,
      expected_draft_revision: buffer.serverRevision,
      expected_current_hash: current.content_hash,
      expected_adopted_revision_id: current.adopted_revision_id,
      operation_id: operationId,
    });
    if (!isPending(operationId)) return;
    if (!mounted.current && result.kind !== 'unknown') void removeEditorDraft(identity).catch(() => {});
    if (result.kind === 'ok' && result.value.scope_key === scopeKey && result.value.content_hash === buffer.serverContentHash) {
      settleAdopted(identity, {
        draftId: result.value.adopted_from_draft_id ?? buffer.serverDraftId,
        revision: buffer.serverRevision,
        contentHash: result.value.content_hash,
        baseContentHash: result.value.content_hash,
        adoptedRevisionId: result.value.revision_id,
      });
      setShowEditor(direct);
      setMessage('已采用新版蓝图。正文和章节状态保持不变。');
      onRefresh();
      return;
    }
    if (result.kind === 'unknown' || result.kind === 'ok') {
      markUnknown(identity, operationId);
      setMessage(null);
      return;
    }
    clearInFlight(identity);
    if (result.kind === 'conflict') {
      setMessage(`未能采用。${result.message}`);
      onRefresh();
      return;
    }
    setMessage(result.kind === 'refused'
      ? `未能采用。${result.message}`
      : result.kind === 'unauthorized'
        ? '需要登录才能采用蓝图。'
        : '蓝图草稿不存在或不可见。');
  };

  const reconcile = async () => {
    const operationId = buffer?.pendingOperationId;
    if (!operationId) {
      setMessage('查不到这次操作，请重新读取当前版本再继续。');
      return;
    }
    if (checking) return;
    setChecking(true);
    const answer = await fetchBlueprintOperation(projectId, operationId).finally(() => setChecking(false));
    if (!isPending(operationId)) return;
    if (answer.kind !== 'ok' || answer.value.project_id !== projectId || answer.value.operation_id !== operationId
      || (answer.value.status !== 'absent' && answer.value.status !== 'applied')) {
      setMessage('暂时无法确认结果，仍待核对。你的本地草稿还在。');
      return;
    }
    if (answer.value.status === 'applied') {
      const receipt = (answer.value.receipt ?? {}) as Record<string, unknown>;
      if (receipt.project_id !== projectId || receipt.operation_id !== operationId || receipt.scope_key !== scopeKey
        || typeof receipt.content_hash !== 'string' || !receipt.content_hash) {
        setMessage('暂时无法确认对应版本，仍待核对。');
        return;
      }
      if (answer.value.kind === 'save_draft' && typeof receipt.draft_id === 'string' && receipt.draft_id
        && (!buffer.serverDraftId || receipt.draft_id === buffer.serverDraftId)
        && typeof receipt.revision === 'number' && receipt.revision === (buffer.serverRevision ?? 0) + 1
        && typeof receipt.base_content_hash === 'string' && receipt.base_content_hash === buffer.baseContentHash) {
        if (!ack(identity, buffer.generation, {
          draftId: receipt.draft_id,
          revision: receipt.revision,
          contentHash: receipt.content_hash,
          baseContentHash: receipt.base_content_hash,
        })) return;
      } else if (answer.value.kind === 'adopt' && typeof receipt.revision_id === 'string' && receipt.revision_id
        && receipt.content_hash === buffer.serverContentHash
        && buffer.serverDraftId && receipt.adopted_from_draft_id === buffer.serverDraftId) {
        settleAdopted(identity, {
          draftId: buffer.serverDraftId,
          revision: buffer.serverRevision ?? 0,
          contentHash: receipt.content_hash,
          adoptedRevisionId: receipt.revision_id,
        });
        setShowEditor(direct);
      } else {
        setMessage('操作已应用，对应的版本仍待核对。请刷新后查看。');
        return;
      }
      if (!mounted.current) void removeEditorDraft(identity).catch(() => {});
      setMessage('核对完成：那次操作已应用。');
      onRefresh();
      return;
    }
    clearUnknown(identity);
    setMessage('核对完成：那次操作没有应用；可以重新保存。');
  };

  const reader = presentation && !editing ? (
    <>
      <BlueprintContentView
        content={current.content}
        actors={actors}
        threads={threadOptions}
        predecessorHandoff={current.predecessor_handoff}
        continuityStatus={current.continuity_status}
      />
      {!outline && current.alignment === 'empty' && current.content.kind === 'book' && presentation.onOpenOutline && (
        <Button className="self-start" variant="accent" onClick={presentation.onOpenOutline}>先写大纲</Button>
      )}
    </>
  ) : null;

  const references = (
    <BlueprintReferences
      projectId={projectId}
      content={editing && buffer ? buffer.content : current.content}
      chapters={chapters}
      onOpenStory={onOpenStory}
      onRemoveMissingReference={editing && !frozen ? removeMissingReference : undefined}
      hideEmpty={Boolean(presentation)}
    />
  );

  const bookFields = editing && buffer?.content.kind === 'book' && (
    <BookBlueprintFields hideStructure={!!outline} projectId={projectId} content={buffer.content} visible={visible}
      disabled={frozen} onChange={changeContent}
      actions={onOpenBookTask && !reviewing ? {
        open: onOpenBookTask, current, session: bookSession,
        manual: dirty || saved || baseMoved, pending, disabled: readingCurrent,
        review: id => useBlueprintStore.getState().requestReview(projectId, 'book', id),
        quote: quote?.draftKey === draftKey ? quote : undefined, clearQuote,
      } : undefined}/>
  );

  return (
    <section aria-label="蓝图编辑" className={presentation ? '@container flex min-w-0 flex-col gap-5' : 'mt-2 rounded-control border border-line p-2'} data-testid="blueprint-editor">
      <div
        className={editing
          ? 'sticky top-0 z-10 flex min-h-8 min-w-0 flex-wrap items-center gap-3 border-b border-line-soft bg-surface py-2'
          : 'flex min-h-8 min-w-0 flex-wrap items-center gap-3'}
      >
        <h3 className="min-w-0 break-words text-body font-semibold text-ink">
          {presentation ? (current.content.kind === 'chapter' ? current.content.title || '章节蓝图' : presentation.heading) : current.scope.kind === 'book' ? '全书蓝图草稿' : '本章蓝图草稿'}
        </h3>
        {!editing && current.alignment !== 'empty' ? presentation?.alignment : null}
        {dirty && !buffer?.unknown && !buffer?.inFlight ? (
          <span className="text-meta text-ink-2">{recovery.status === 'saved'
            ? (typeof indexedDB === 'undefined' ? '仅当前窗口保留' : '本机已记下') : recovery.status === 'failed' ? '本机未能保存' : '未保存修改'}</span>
        ) : editing && canAdopt ? <span className="text-meta text-ink-2">草稿已保存</span> : null}
        <span className="ml-auto flex flex-wrap items-center gap-1">
          {!editing && (
            <Button variant="secondary" onClick={startEditing}>{dirty || direct ? '继续写' : '编辑蓝图'}</Button>
          )}
          {presentation?.onOpenDocument && <Button variant="quiet" onClick={presentation.onOpenDocument}>打开正文</Button>}
          {editing && dirty && !baseMoved && !buffer?.unknown && !conflict && (
            <Button variant="accent" disabled={frozen || readingCurrent || Boolean(limit)} onClick={() => void save()}>
              {buffer?.inFlight ? '正在保存…' : '保存草稿'}
            </Button>
          )}
          {editing && (dirty || saved) && !reviewing && !baseMoved && !buffer?.unknown && !conflict && (
            <Button variant="secondary" disabled={frozen || readingCurrent || Boolean(limit)}
              onClick={() => { setMore(false); setReview({buffer, current}); }}>核对并采用</Button>
          )}
          {!buffer?.unknown && (
            <Button variant="quiet" aria-expanded={more} onClick={() => setMore(!more)}>更多</Button>
          )}
        </span>
      </div>
      {more && <div className="flex flex-wrap gap-1">
        {editing && <Button variant="quiet" disabled={frozen} onClick={returnToReading}>返回阅读</Button>}
        {presentation?.chapterActions}
        {onOpenHistory && <Button variant="quiet" onClick={onOpenHistory}>历史</Button>}
        {presentation && <Button variant="quiet" onClick={() => { setRefresh(v => v + 1); setMore(false); }}>刷新建议</Button>}
        {!dirty && <Button variant="quiet" onClick={() => { setShowOther(v => !v); setMore(false); }}>
          {showOther ? '收起其他草稿' : '其他草稿'}
        </Button>}
        {dirty && <Button variant="quiet" disabled={frozen} onClick={() => {
          setDiscardTarget(buffer); setMore(false); setReview(undefined);
        }}>放弃这次修改</Button>}
      </div>}
      {buffer && buffer === discardTarget && dirty && (
        <div role="alertdialog" aria-label="确认放弃修改" className="space-y-2 rounded-control border border-line p-3 text-ui">
          <p>放弃「{presentation?.heading || (scopeKey === 'book' ? '全书大纲' : '章节构思')}
            {current.content.kind === 'chapter' ? ' · ' + current.content.title : ''}」这次未保存的修改？已保存的草稿和正文会保留。</p>
          <Button variant="secondary" onClick={() => setDiscardTarget(null)}>取消</Button>
          <Button variant="quiet" disabled={frozen} onClick={confirmDiscard}>确认放弃</Button>
        </div>
      )}
      {localReadFailed && <div className="flex flex-wrap items-center gap-2 text-ui text-orange" role="alert">
        为保留上次的文字，核对前暂缓编辑。
        <Button variant="secondary" onClick={() => {
          setCheckedLocal(false);
          setLocalReadFailed(false);
          setMessage(null);
          setLocalAttempt(attempt => attempt + 1);
        }}>重新读取本机草稿</Button>
      </div>}
      {limit && <p role="alert" className="text-ui text-orange">{limit}</p>}
      {dirty && recovery.status === 'failed' && !buffer?.unknown && (
        <div role="alert" className="flex flex-wrap items-center gap-2 text-ui text-orange">
          离开前请保存到项目或复制文字。
          <Button variant="secondary" onClick={recovery.retry}>重试保存</Button>
          <Button variant="quiet" onClick={() => void copyText()}>复制文字</Button>
        </div>
      )}
      {copyNote && <p role="status">{copyNote}</p>}
      {editing && reviewing && buffer && !baseMoved && !frozen && (
        <section data-testid="blueprint-manual-review" className="space-y-3 rounded-control border border-line p-3">
          <h4 className="text-body font-medium">核对{scopeKey === 'book' ? '全书大纲和设定' : '本章构思和场景'}</h4>
          <BlueprintProposalDiff before={current.content} after={buffer.content} projectId={projectId}/>
          <p className="text-ui text-ink-2">采用后会更新{scopeKey === 'book' ? '整份全书蓝图' : '整份本章蓝图'}，保留历史版本和正文。</p>
          <Button variant="accent" disabled={readingCurrent || Boolean(limit)}
            onClick={() => void (dirty ? save(true) : adopt())}>采用这版</Button>
          <Button variant="quiet" onClick={() => setReview(undefined)}>返回修改</Button>
        </section>
      )}
      {(presentation || (scopeKey === 'book' && onOpenBookTask)) && checkedLocal && !buffer?.unknown && !reviewing && (
        <BlueprintSuggestionReview current={current} scope={scopeKey} dirty={dirty}
          refreshToken={JSON.stringify([proposalRefreshToken, refresh])}
          disabled={localReadFailed || readingCurrent || Boolean(buffer?.inFlight)}
          onBusy={setReviewBusy}
          onPending={scopeKey === 'book' && onOpenBookTask ? setPending : undefined}
          onComplete={(status, reload) => {
            setMessage(status);
            setShelfEpoch(v => v + 1);
            if (reload) onRefresh();
          }}/>
      )}
      {checkedLocal && !localReadFailed && !dirty && !frozen && (!editing || direct) ? (
        <BlueprintDraftShelf
          key={JSON.stringify([current.content_hash, current.adopted_revision_id, buffer?.serverRevision, shelfEpoch])}
          current={current}
          scope={scopeKey}
          outline={Boolean(outline)}
          showOther={showOther}
          editing={editing}
          activeDraft={buffer}
          onChoose={chooseDraft}
          fallback={current.alignment === 'empty' ? reader : null}
        />
      ) : null}
      {!editing && dirty && buffer ? (
        <div className="space-y-2 border-b border-line-soft pb-3">
          <p className="text-meta text-ink-2">本机未保存的草稿</p>
          <p className="line-clamp-3 whitespace-pre-wrap break-words text-body text-ink [overflow-wrap:anywhere]">
            {draftExcerpt(buffer.content, current.content)}
          </p>
        </div>
      ) : null}

      {editing && buffer && baseMoved ? (
        <div className="mt-2 rounded-control bg-inset p-2" role="status" data-testid="blueprint-base-moved">
          <p className="text-ui text-orange">
            {current.scope.kind === 'book' ? '全书蓝图有更新。' : '本章或全书蓝图有更新。'}请对照两版，原草稿会保留。
          </p>
          <div className="mt-1 flex flex-wrap gap-1">
            <Button size="xs" variant="quiet" onClick={() => setCompareTarget(showCompare ? null : current)}>
              {showCompare ? '收起比较' : '比较当前版本'}
            </Button>
            {showCompare ? <Button size="xs" variant="quiet" disabled={frozen} onClick={rebaseToCurrent}>基于当前版本另存副本</Button> : null}
          </div>
          {showCompare ? (
            <div className="mt-2" data-testid="blueprint-base-compare">
              <BlueprintProposalDiff before={current.content} after={buffer.content} projectId={projectId} />
            </div>
          ) : null}
        </div>
      ) : null}
      {message && !buffer?.unknown && <p className="text-ui text-ink-2" role="status">{message}</p>}
      {conflict && !baseMoved && dirty && <Button variant="secondary" className="self-start"
        disabled={frozen || readingCurrent || Boolean(limit)} onClick={() => void save(false, true)}>另存为新草稿</Button>}
      {buffer?.unknown && (
        <div className="flex flex-wrap items-center gap-2 text-ui text-orange" role="alert">
          {message || '草稿还在，先核对上次保存结果'}
          <Button variant="secondary" disabled={checking} onClick={() => void reconcile()}>核对结果</Button>
          <Button variant="quiet" onClick={() => void copyText()}>复制文字</Button>
        </div>
      )}
      {editing && buffer ? (
        <div className="mt-2" {...recovery.composition} onSelectCapture={event => {
          if (!onOpenBookTask || buffer.content.kind !== 'book' || !(event.target instanceof HTMLTextAreaElement)) return;
          const field = event.target;
          const label = field.closest<HTMLElement>('[data-book-source]')?.dataset.bookSource
            ?? (field.getAttribute('aria-label') === '大纲原文' ? '整体结构' : null);
          if (!label) return;
          const text = field.value.slice(field.selectionStart, field.selectionEnd);
          useBlueprintStore.setState({ bookQuote: text.trim() ? { draftKey, label, text } : null });
        }}>
          {outline && buffer.content.kind === 'book' ? (
            <>
              {outline(buffer.content, changeContent, frozen)}
              <div className="mt-4 space-y-3 border-t border-line-soft pt-2">
                <Button variant="quiet" aria-expanded={settings} onClick={() => setSettings(!settings)}>
                  <span aria-hidden="true" className="mr-1">{settings ? '▾' : '▸'}</span><span>全书设定</span>
                </Button>
                {settings && <>
                  {bookFields}
                  {references}
                </>}
              </div>
            </>
          ) : buffer.content.kind === 'book' ? (
            bookFields
          ) : (
            <ChapterBlueprintFields
              inlineActions={writingActions ? selection => writingActions(buffer.content, selection) : undefined}
              projectId={projectId}
              chapterId={current.scope.kind === 'chapter' ? current.scope.chapter_id : undefined}
              content={buffer.content}
              actors={actors}
              predecessorHandoff={current.predecessor_handoff}
              continuityStatus={current.continuity_status}
              disabled={frozen}
              settlementRefreshToken={settlementRefreshToken}
              onOpenProposalLink={onOpenProposalLink}
              onChange={changeContent}
            />
          )}
        </div>
      ) : null}
      {current.alignment !== 'empty' ? reader : null}
      {!outline || !editing ? references : null}
      {(!editing || (!outline && buffer?.content.kind === 'book')) && writingActions?.(dirty && buffer ? buffer.content : current.content)}
    </section>
  );
}
