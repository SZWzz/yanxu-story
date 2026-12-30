import { useEffect, useState, type ReactNode } from 'react';

import { Button } from '../../components/ui/Button';
import { DraftDiffViewer } from '../../components/editor/DraftDiffViewer';
import { newOperationId } from '../../lib/operationId';
import { approvalFieldLabel, formatHumanValue } from '../../lib/authorLabels';
import { useEditorDrafts, editorDraftDirty, editorDraftKey, blueprintEditorIdentity, loadEditorDraft, persistEditorDraft, removeEditorDraft } from './editorDrafts';
import {
  adoptBlueprintDraft,
  fetchBlueprintOperation,
  saveBlueprintDraft,
  type SaveDraftRequest,
} from './services';
import type { BlueprintContent, BlueprintCurrent, BlueprintReference } from './types';
import { BookBlueprintFields } from './BookBlueprintFields';
import { ChapterBlueprintFields } from './ChapterBlueprintFields';
import { BlueprintReferences } from './BlueprintReferences';
import { bookFieldCount, BlueprintContentView } from './BlueprintContentView';
import { fetchThreads } from '../../services/story';

/**
 * 蓝图编辑器（B07）：采用基线只读 + 工作副本表单。
 *
 * 三个动作是分开的，而且各有各的后果：
 *
 * * **保存工作副本**：把作者这一版存到服务端草稿表。`current`（采用版本）**不变**。
 * * **采用此版本**：必须建立在已保存、且本地干净的工作副本上 —— 未保存的输入不能采用。
 * * **放弃修改**：丢掉本地缓冲，回到服务端基线。
 *
 * 结果未知时只允许核对（`GET /operations/{id}`），不允许再发一次保存。
 */

function scopeKeyOf(current: BlueprintCurrent): string {
  return current.scope.kind === 'book' ? 'book' : `chapter:${current.scope.chapter_id}`;
}

function readableBlueprintText(content: BlueprintContent): string {
  const skip = new Set(['kind', 'references']);
  return Object.entries(content)
    .filter(([key]) => !skip.has(key))
    .map(([key, value]) => `${approvalFieldLabel(key)}：${formatHumanValue(value)}`)
    .join('\n');
}

export function BlueprintEditor({
  projectId,
  current,
  chapters = [],
  actors = [],
  onOpenStory,
  onOpenProposalLink,
  settlementRefreshToken,
  onRefresh,
  presentation,
}: {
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
  presentation?: { heading: string; alignment: ReactNode; onOpenDocument?: () => void; chapterActions?: ReactNode };
}) {
  const scopeKey = scopeKeyOf(current);
  const identity = blueprintEditorIdentity(projectId, scopeKey);
  const buffer = useEditorDrafts((state) => state.buffers[editorDraftKey(identity)] ?? null);
  const seed = useEditorDrafts((state) => state.seed);
  const edit = useEditorDrafts((state) => state.edit);
  const markSaving = useEditorDrafts((state) => state.markSaving);
  const markUnknown = useEditorDrafts((state) => state.markUnknown);
  const clearUnknown = useEditorDrafts((state) => state.clearUnknown);
  const clearInFlight = useEditorDrafts((state) => state.clearInFlight);
  const ack = useEditorDrafts((state) => state.ack);
  const settleAdopted = useEditorDrafts((state) => state.settleAdopted);
  const discard = useEditorDrafts((state) => state.discard);
  const [message, setMessage] = useState<string | null>(null);
  const [showEditor, setShowEditor] = useState(false);
  const [showCompare, setShowCompare] = useState(false);
  const [threadOptions, setThreadOptions] = useState<Array<{ id: string; title: string }>>([]);

  useEffect(() => {
    if (!presentation || current.content.kind !== 'chapter' || typeof fetchThreads !== 'function') return;
    let active = true;
    void fetchThreads(projectId, { limit: 50 })
      .then((res) => {
        if (!active || res.kind !== 'ok') return;
        setThreadOptions(res.threads.map((row) => ({ id: row.id, title: row.title })));
      })
      .catch(() => {});
    return () => { active = false; };
  }, [projectId, presentation, current.content.kind]);

  // 服务端读到新的基线：本地干净时跟上，本地脏时保留作者的字（seed 自己判断）。
  useEffect(() => {
    seed(identity, {
      content: current.content,
      baseContentHash: current.content_hash,
      baseAdoptedRevisionId: current.adopted_revision_id,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [current.content_hash, current.adopted_revision_id, current.content, projectId, scopeKey]);

  const dirty = buffer ? editorDraftDirty(buffer) : false;
  const canAdopt = Boolean(buffer)
    && !dirty
    && !buffer?.inFlight
    && !buffer?.unknown
    && Boolean(buffer?.serverDraftId);
  const editing = showEditor && buffer !== null;
  const filled = bookFieldCount(editing && buffer ? buffer.content : current.content);
  /** 副本基于的服务端版本已经变了：旧稿保留，但采用必须重新建立基础。 */
  const baseMoved = Boolean(buffer && buffer.baseContentHash !== current.content_hash);

  const rebaseToCurrent = () => {
    if (!buffer) return;
    // 作者的文字原样保留，只把基础换成服务端当前版本：保存时会写成**新的** manual 草稿。
    seed(identity, {
      content: buffer.content,
      baseContentHash: current.content_hash,
      baseAdoptedRevisionId: current.adopted_revision_id,
    }, { replace: true });
    setShowCompare(false);
    setMessage('已基于当前服务端版本另存为新的手工副本；原文字保留，保存后会写成新草稿。');
  };

  // 整页刷新也留得住：脏工作副本镜像进本地恢复存储（kind=blueprint）；变干净就删掉。
  useEffect(() => {
    if (!buffer) return;
    const timer = setTimeout(() => {
      void persistEditorDraft(identity, buffer).catch(() => {});
    }, 600);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [buffer]);

  // 打开时先看本地有没有未保存的工作副本。本地干净才恢复；作者已经动过就不抢。
  useEffect(() => {
    let active = true;
    void loadEditorDraft(identity)
      .then((local) => {
        if (!active || !local) return;
        const state = useEditorDrafts.getState();
        const existing = state.read(identity);
        if (existing && editorDraftDirty(existing)) return;
        state.seed(identity, {
          content: local.content,
          baseContent: current.content,
          baseContentHash: local.baseFingerprint ?? current.content_hash,
          baseAdoptedRevisionId: current.adopted_revision_id,
        }, { replace: true });
        setShowEditor(true);
        setMessage(local.baseFingerprint === current.content_hash
          ? '已恢复你上次未保存的蓝图工作副本。'
          : '本地有一份与当前蓝图版本不同的未保存稿；已保留，请比较后再保存或放弃。');
      })
      .catch(() => {});
    return () => { active = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, scopeKey, current.content_hash, current.adopted_revision_id]);

  const startEditing = () => {
    seed(identity, {
      content: buffer?.content ?? current.content,
      baseContentHash: buffer?.baseContentHash ?? current.content_hash,
      baseAdoptedRevisionId: buffer?.baseAdoptedRevisionId ?? current.adopted_revision_id,
      serverDraftId: buffer?.serverDraftId ?? null,
      serverRevision: buffer?.serverRevision ?? null,
      serverContentHash: buffer?.serverContentHash ?? null,
    });
    setMessage(null);
    setShowEditor(true);
  };

  const removeMissingReference = (reference: BlueprintReference) => {
    if (!editing || !buffer || buffer.inFlight || reference.kind !== 'entity') return;
    const references = buffer.content.references.filter(
      (row) => row.kind !== reference.kind || row.id !== reference.id,
    );
    if (references.length === buffer.content.references.length) return;
    edit(identity, { ...buffer.content, references } as BlueprintContent);
    setMessage('已从本地工作副本移除缺失资料引用；保存后仍需明确采用才会更新当前蓝图。');
  };

  const save = async (adoptAfterSave = false) => {
    if (!buffer || buffer.inFlight) return;
    if (buffer.unknown) {
      setMessage('上一次保存的结果还未确认；先核对，不要重复提交。');
      return;
    }
    const sentGeneration = buffer.generation;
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
      draft_id: buffer.serverDraftId,
      expected_draft_revision: buffer.serverRevision,
    };
    const result = await saveBlueprintDraft(projectId, request);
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
        const adopted = await adoptBlueprintDraft(projectId, {
          draft_id: result.value.draft_id,
          expected_draft_revision: result.value.revision,
          expected_current_hash: current.content_hash,
          expected_adopted_revision_id: current.adopted_revision_id,
          operation_id: adoptOpId,
        });
        if (adopted.kind === 'ok') {
          settleAdopted(identity, {
            draftId: adopted.value.adopted_from_draft_id ?? result.value.draft_id,
            revision: result.value.revision,
            contentHash: adopted.value.content_hash,
            baseContentHash: adopted.value.content_hash,
            adoptedRevisionId: adopted.value.revision_id,
          });
          setMessage('已保存并采用。当前蓝图版本已更新；正文与章节状态未被改动。');
          onRefresh();
          return;
        }
        if (adopted.kind === 'unknown') {
          markUnknown(identity, adoptOpId);
          setMessage(`工作副本已保存，但采用结果未知（${adopted.detail}）；已冻结，请先核对操作号。`);
          return;
        }
        if (adopted.kind === 'conflict') {
          setMessage(`工作副本已保存，但采用被拒绝：${adopted.message}。请重新读取当前版本后再比较。`);
          onRefresh();
          return;
        }
        setMessage(adopted.kind === 'refused'
          ? `工作副本已保存，但采用被拒绝：${adopted.message}`
          : adopted.kind === 'unauthorized'
            ? '工作副本已保存，但需要登录才能采用蓝图。'
            : '工作副本已保存，但蓝图草稿不存在或不可见。');
        return;
      }
      setMessage(settled
        ? '工作副本已保存；采用版本尚未改变，需要点「采用此版本」。'
        : '保存已回执，但你在保存期间继续编辑；当前文字仍是你的本地稿。');
      return;
    }
    if (result.kind === 'unknown') {
      markUnknown(identity, operationId);
      setMessage(`保存结果未知（${result.detail}）；已冻结写入，请先核对。`);
      return;
    }
    if (result.kind === 'conflict') {
      clearInFlight(identity);
      setMessage(`保存被拒绝：${result.message}（本地文字保留）`);
      return;
    }
    setMessage(result.kind === 'refused'
      ? `保存被拒绝：${result.message}`
      : result.kind === 'unauthorized'
        ? '需要登录才能保存蓝图。'
        : '蓝图草稿不存在或不可见。');
    clearInFlight(identity);
  };

  const adopt = async () => {
    if (!buffer?.serverDraftId || !buffer.serverRevision) return;
    const operationId = newOperationId();
    setMessage(null);
    const result = await adoptBlueprintDraft(projectId, {
      draft_id: buffer.serverDraftId,
      expected_draft_revision: buffer.serverRevision,
      expected_current_hash: current.content_hash,
      expected_adopted_revision_id: current.adopted_revision_id,
      operation_id: operationId,
    });
    if (result.kind === 'ok') {
      settleAdopted(identity, {
        draftId: result.value.adopted_from_draft_id ?? buffer.serverDraftId,
        revision: buffer.serverRevision,
        contentHash: result.value.content_hash,
        baseContentHash: result.value.content_hash,
        adoptedRevisionId: result.value.revision_id,
      });
      setMessage('已采用。当前蓝图版本已更新；正文与章节状态未被改动。');
      onRefresh();
      return;
    }
    if (result.kind === 'unknown') {
      markUnknown(identity, operationId);
      setMessage(`采用结果未知（${result.detail}）；已冻结，请先核对操作号。`);
      return;
    }
    if (result.kind === 'conflict') {
      setMessage(`采用被拒绝：${result.message}。请重新读取当前版本后再比较。`);
      onRefresh();
      return;
    }
    setMessage(result.kind === 'refused'
      ? `采用被拒绝：${result.message}`
      : result.kind === 'unauthorized'
        ? '需要登录才能采用蓝图。'
        : '蓝图草稿不存在或不可见。');
  };

  const reconcile = async () => {
    const operationId = buffer?.pendingOperationId;
    if (!operationId) {
      clearUnknown(identity);
      setMessage('没有可核对的操作号；可以重新读取当前版本后再继续。');
      return;
    }
    const answer = await fetchBlueprintOperation(projectId, operationId);
    if (answer.kind !== 'ok') {
      setMessage('核对没有到达服务端；结果仍然未知，本地文字保留。');
      return;
    }
    const status = String(answer.value.status ?? 'absent');
    if (status === 'applied') {
      const receipt = (answer.value.receipt ?? {}) as Record<string, unknown>;
      if (typeof receipt.draft_id === 'string' && typeof receipt.revision === 'number') {
        ack(identity, buffer!.generation, {
          draftId: receipt.draft_id,
          revision: receipt.revision,
          contentHash: String(receipt.content_hash ?? ''),
          baseContentHash: String(receipt.base_content_hash ?? ''),
        });
      } else {
        clearUnknown(identity);
      }
      setMessage('核对完成：那次操作已应用。');
      onRefresh();
      return;
    }
    clearUnknown(identity);
    setMessage('核对完成：那次操作没有应用；可以重新保存。');
  };

  return (
    <section aria-label="蓝图编辑" className={presentation ? '@container flex min-w-0 flex-col gap-5' : 'mt-2 rounded-control border border-line p-2'} data-testid="blueprint-editor">
      <div className="flex min-h-8 min-w-0 flex-wrap items-center gap-3">
        <h3 className="min-w-0 break-words text-body font-semibold text-ink">
          {presentation ? (current.content.kind === 'chapter' ? current.content.title || '章节蓝图' : presentation.heading) : current.scope.kind === 'book' ? '全书蓝图工作副本' : '本章蓝图工作副本'}
        </h3>
        {presentation ? presentation.alignment : null}
        {presentation && filled !== null ? <span className="font-mono text-meta text-ink-3">{filled} / 6 已填写</span> : null}
        <span className={presentation ? 'sr-only' : 'text-ui text-ink-3'}>
          {current.adopted_revision_id ? `采用版本 ${current.adopted_revision_id}` : '尚无采用版本'}
          {dirty ? ' · 有未保存修改' : ''}
        </span>
        {/*
          动作分两组：左边是"改这一版"（编辑/放弃/保存/采用），右边是"离开这一版"
          （打开正文、确认本章完成）。组间一根竖线，否则五个同色文字排成一行，
          作者分不出哪个是按钮、哪个是主操作。
        */}
        <span className="ml-auto flex flex-wrap items-center gap-1">
          {editing ? (
            <>
              <Button className={presentation ? 'h-8 rounded-control! text-red' : 'text-red'} size="sm" variant="secondary" disabled={buffer?.inFlight} onClick={() => { discard(identity); void removeEditorDraft(identity).catch(() => {}); setShowEditor(false); setMessage(null); }}>
                放弃修改
              </Button>
              <Button className={presentation ? 'h-8 rounded-control!' : undefined} size="sm" variant="secondary" disabled={!editing || !buffer || buffer.inFlight} onClick={() => { void save(false); }}>
                {buffer?.inFlight ? '正在保存…' : '保存工作副本'}
              </Button>
              <Button className={presentation ? 'h-8 rounded-control! bg-accent-ink dark:bg-accent dark:text-canvas' : undefined} size="sm" variant="accent" disabled={!editing || !buffer || buffer.inFlight || Boolean(buffer.unknown)} onClick={() => { void save(true); }}>
                保存并采用
              </Button>
            </>
          ) : (
            <Button className={presentation ? 'h-8 rounded-control!' : undefined} size="sm" variant="secondary" onClick={startEditing} aria-label="编辑蓝图">
              编辑蓝图
            </Button>
          )}
          {(!presentation || current.content.kind === 'book' || editing) ? <Button className={presentation ? 'h-8 rounded-control!' : undefined} size="sm" variant="secondary" disabled={!canAdopt} onClick={() => { void adopt(); }}>
            采用此版本
          </Button> : null}
          {presentation?.onOpenDocument || presentation?.chapterActions ? (
            <span aria-hidden className="mx-1 h-4 w-px shrink-0 bg-line-strong" />
          ) : null}
          {presentation?.onOpenDocument ? <Button className="h-8 rounded-control!" size="sm" variant="secondary" onClick={presentation.onOpenDocument}>打开正文</Button> : null}
          {presentation?.chapterActions}
          {buffer?.unknown ? (
            <Button size="sm" variant="secondary" onClick={() => { void reconcile(); }}>核对操作结果</Button>
          ) : null}
        </span>
      </div>
      {presentation && current.content.kind === 'chapter' ? <p className="-mt-3 font-mono text-meta text-ink-3">出场人物 {current.content.participant_entity_ids.length} · 故事线规划 {current.content.thread_plans.length} · 引用资料 {current.content.references.length}</p> : null}

      {editing && buffer && baseMoved ? (
        <div className="mt-2 rounded-control bg-inset p-2" role="status" data-testid="blueprint-base-moved">
          <p className="text-ui text-orange">
            基础规划已在其他入口变化（服务端当前 {current.content_hash.slice(0, 12)}，本地副本基于{' '}
            {buffer.baseContentHash.slice(0, 12)}）；旧稿保留，不会自动改写。
          </p>
          <div className="mt-1 flex flex-wrap gap-1">
            <Button size="xs" variant="quiet" onClick={() => setShowCompare((value) => !value)}>
              {showCompare ? '收起比较' : '比较当前版本'}
            </Button>
            <Button size="xs" variant="quiet" onClick={rebaseToCurrent}>基于当前版本另存副本</Button>
          </div>
          {showCompare ? (
            <div className="mt-2" data-testid="blueprint-base-compare">
              <DraftDiffViewer
                beforeLabel="服务端当前版本"
                afterLabel="本地工作副本"
                before={readableBlueprintText(current.content)}
                after={readableBlueprintText(buffer.content)}
              />
            </div>
          ) : null}
        </div>
      ) : null}
      {message ? <p className="mt-2 text-ui text-ink-2" role="status">{message}</p> : null}
      {buffer?.unknown ? (
        <p className="mt-1 text-ui text-orange" role="alert">
          上一次写入的结果未知；在核对之前不会重复提交。
        </p>
      ) : null}
      {editing && buffer ? (
        <div className="mt-2">
          {buffer.content.kind === 'book' ? (
            <BookBlueprintFields
              projectId={projectId}
              content={buffer.content}
              disabled={buffer.inFlight}
              onChange={(next) => edit(identity, next as BlueprintContent)}
            />
          ) : (
            <ChapterBlueprintFields
              projectId={projectId}
              chapterId={current.scope.kind === 'chapter' ? current.scope.chapter_id : undefined}
              content={buffer.content}
              actors={actors}
              predecessorHandoff={current.predecessor_handoff}
              continuityStatus={current.continuity_status}
              disabled={buffer.inFlight}
              settlementRefreshToken={settlementRefreshToken}
              onOpenProposalLink={onOpenProposalLink}
              onChange={(next) => edit(identity, next as BlueprintContent)}
            />
          )}
        </div>
      ) : null}
      {presentation && !editing ? (
        <BlueprintContentView
          key={`${projectId}:${scopeKey}`}
          content={current.content}
          actors={actors}
          threads={threadOptions}
          predecessorHandoff={current.predecessor_handoff}
          continuityStatus={current.continuity_status}
        />
      ) : null}
      {!editing && dirty ? (
        <p className="mt-2 text-ui text-orange" role="status">
          本地还有未保存的蓝图修改；保存后才能采用。
        </p>
      ) : null}
      <BlueprintReferences
        projectId={projectId}
        content={editing && buffer ? buffer.content : current.content}
        chapters={chapters}
        onOpenStory={onOpenStory}
        onRemoveMissingReference={editing && !buffer?.inFlight ? removeMissingReference : undefined}
        hideEmpty={Boolean(presentation)}
      />
    </section>
  );
}
