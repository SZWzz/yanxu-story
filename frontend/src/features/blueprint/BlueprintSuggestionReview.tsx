import { useEffect, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { fetchPendingProposals, type PendingProposal } from '../../services/version';
import { BlueprintProposalDiff } from '../version/BlueprintProposalDiff';
import {
  copyReviewedProposal, matchesProposal, proposalIsFresh, useProposalDecisions, type ReviewedProposal,
} from '../version/blueprintReview';
import { fetchBlueprintDraft } from './services';
import { useBlueprintStore } from './state';
import type { BlueprintCurrent } from './types';
import type { SuggestionStatus } from './BookSettingsPanel';

interface Props {
  current: BlueprintCurrent;
  scope: string;
  refreshToken: string;
  disabled: boolean;
  dirty: boolean;
  onBusy: (busy: boolean) => void;
  onPending?: (status?: SuggestionStatus) => void;
  onComplete: (status: string, refresh: boolean) => void;
}

/** This is another reader of the version inbox. Closing it never decides a proposal. */
export function BlueprintSuggestionReview({ current, scope, refreshToken, disabled, dirty, onBusy, onPending, onComplete }: Props) {
  const project = current.project_id;
  const reviewRequest = useBlueprintStore(s => s.reviewRequest);
  const target = reviewRequest?.projectId === project && reviewRequest.scopeKey === scope ? reviewRequest : null;
  const decisions = useProposalDecisions(project, scope);
  const [pending] = decisions.pending;
  const [items, setItems] = useState<PendingProposal[]>([]);
  const [selected, setSelected] = useState<PendingProposal | null>(null);
  const [detail, setDetail] = useState<ReviewedProposal>();
  const [options, setOptions] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  const [loading, setLoading] = useState(true);
  const focus = useRef<HTMLDivElement>(null);
  const active = useRef(true);
  const locked = decisions.busy || Boolean(pending);
  const busy = disabled || locked;
  useEffect(() => {
    active.current = true;
    return () => { active.current = false; };
  }, []);
  useEffect(() => {
    onBusy(locked);
    return () => onBusy(false);
  }, [locked, onBusy]);

  useEffect(() => {
    const refresh = () => setRetry(v => v + 1);
    window.addEventListener('focus', refresh);
    return () => window.removeEventListener('focus', refresh);
  }, []);

  // Read the requested id before the normal page cutoff, including old links
  // into a chapter whose pending suggestions span more than one page.
  const handled = useRef<number | undefined>(undefined);
  useEffect(() => {
    let live = true;
    const exact = target && target.token !== handled.current ? target : null;
    setLoading(true);
    setError('');
    setOptions(false);
    setConfirm(false);
    if (exact) setSelected(null);
    void fetchPendingProposals(project, { scopeKey: scope, draftId: exact?.draftId }).then(result => {
      if (!live) return;
      if (result.kind !== 'ok') {
        setError('暂时读不到助手建议。');
        return;
      }
      const rows = result.proposals.filter(row => row.scope_key === scope && row.status === 'proposed'
        && (!exact?.draftId || row.id === exact.draftId));
      if (exact) {
        handled.current = exact.token;
        const requested = rows[0] ?? null;
        setSelected(requested);
        if (!requested) setError('这条建议已处理或不在当前蓝图中。');
        // The exact lookup may be outside the first page. Retain the inbox while
        // it refreshes, and keep the directly requested item independently.
        const includeRequested = (page: PendingProposal[]) => {
          const others = page.filter(row => row.id !== exact.draftId && row.scope_key === scope && row.status === 'proposed');
          return requested ? [requested, ...others] : others;
        };
        if (!exact.draftId) {
          setItems(rows);
          return;
        }
        setItems(includeRequested);
        void fetchPendingProposals(project, { scopeKey: scope }).then(page => {
          if (live && page.kind === 'ok') setItems(includeRequested(page.proposals));
        }).catch(() => { /* The exact suggestion is still reviewable. */ });
      } else {
        setItems(rows);
        setSelected(previous => rows.find(row => row.id === previous?.id) ?? null);
      }
    }).catch(() => { if (live) setError('暂时读不到助手建议。'); })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [project, scope, target, refreshToken, retry, decisions.epoch, current.content_hash, current.adopted_revision_id]);

  useEffect(() => {
    setDetail(undefined);
    setOptions(false);
    setConfirm(false);
    if (!selected || loading) return;
    const abort = new AbortController();
    void fetchBlueprintDraft(project, selected.id, abort.signal).then(result => {
      if (abort.signal.aborted) return;
      if (result.kind !== 'ok' || !matchesProposal(project, selected, result.value, current)) {
        setError('无法核对这条建议，请重新读取。');
        return;
      }
      setDetail({ current, proposal: selected, draft: result.value });
    }).catch(() => { if (!abort.signal.aborted) setError('暂时读不到这条建议。'); });
    return () => abort.abort();
  }, [current, loading, project, selected]);

  const reviewed = !loading && !error && detail?.proposal === selected && detail?.current === current
    && (!target || target.token === handled.current) ? detail : null;
  const fresh = reviewed && proposalIsFresh(reviewed);
  useEffect(() => {
    onPending?.(loading ? undefined : {
      id: selected?.id ?? items[0]?.id, failed: Boolean(error), reviewed: !!reviewed,
    });
  }, [onPending, loading, selected, items, error, reviewed]);
  useEffect(() => {
    if (target && reviewed) focus.current?.focus();
  }, [target, reviewed]);
  function select(row: PendingProposal | null) {
    setSelected(row);
    setError('');
    decisions.clearError();
  }
  async function act(action: 'adopt' | 'reject' | 'save_draft') {
    if (!reviewed || busy || (action === 'adopt' && (!fresh || dirty))) return;
    const result = await decisions.decide(reviewed, action);
    if (!active.current) return;
    if (result === 'applied') {
      select(null);
      onComplete(action === 'adopt' ? '已采用这版蓝图，正文保持不变。' :
        action === 'save_draft' ? '已另存为新草稿。原建议和正在写的手稿都保留。' : '已驳回建议。', action === 'adopt');
    } else if (result === 'conflict') {
      setSelected(null);
      setRetry(v => v + 1);
      onComplete('蓝图或建议有更新，请重新核对。', true);
    }
  }

  if (pending) return (
    <div className="flex flex-wrap items-center gap-2 text-ui text-orange" role="alert">
      草稿还在，先核对上次保存结果
      <Button variant="secondary" disabled={decisions.busy} onClick={async () => {
        const result = await decisions.check(pending);
        if (!active.current || !result) return;
        select(null);
        onComplete(result === 'applied' ? '核对完成，上次操作已生效。' : '上次操作未生效。', true);
      }}>核对结果</Button>
    </div>
  );
  if (!error && !decisions.error && !items.length && !selected) return null;
  return (
    <section aria-label="助手建议" className="min-w-0 space-y-2 border-b border-line-soft pb-2 text-ui">
      <div className="flex flex-wrap items-center gap-2">
        {!!items.length && <Button variant="secondary" aria-expanded={Boolean(selected)} disabled={busy || loading}
          onClick={() => select(selected ? null : items[0])}>助手建议</Button>}
        {selected && items.length > 1 && (
          <select aria-label="选择建议" disabled={busy || loading} value={selected.id} className="max-w-full bg-surface"
            onChange={event => select(items.find(item => item.id === event.target.value) ?? null)}>
            {items.map((row,i) => <option key={row.id} value={row.id}>第 {i+1} 版 · {new Date(row.updated_at).toLocaleString('zh-CN')}</option>)}
          </select>
        )}
        {selected && !error && !reviewed && <span role="status">正在核对建议…</span>}
      </div>
      {error && <p role="alert">{error} <Button variant="quiet" onClick={() => setRetry(v => v+1)}>重新读取建议</Button></p>}
      {decisions.error && <p role="alert" className="text-orange">{decisions.error}</p>}
      {reviewed && <div data-testid="blueprint-suggestion-review" ref={focus} tabIndex={-1} className="space-y-3">
        <BlueprintProposalDiff before={current.content} after={reviewed.draft.content} projectId={project}
          unavailableVoices={reviewed.draft.source?.book_settings?.unavailable_voice_count}/>
        {!fresh && <p className="text-orange">建议基于旧版或来源无法确认。请对照当前版，另存后继续改。</p>}
        {dirty && <p className="text-ink-2">正在写的手稿会保留。可将这条建议另存，或先保存手稿再继续改。</p>}
        <div className="flex flex-wrap gap-1">
          {fresh && !dirty ? <>
            <Button variant="accent" disabled={busy} onClick={() => void act('adopt')}>采用这版</Button>
            <Button variant="secondary" disabled={busy} onClick={() => {
              copyReviewedProposal(reviewed);
              select(null);
            }}>继续改</Button>
          </> : (
            <Button variant="secondary" disabled={busy} onClick={() => void act('save_draft')}>另存为新草稿</Button>
          )}
          <Button variant="quiet" disabled={decisions.busy} onClick={() => select(null)}>先放下</Button>
          <Button variant="quiet" disabled={busy} aria-expanded={options}
            onClick={() => { setOptions(!options); setConfirm(false); }}>建议选项</Button>
          {options && !confirm && <Button variant="quiet" disabled={busy} onClick={() => setConfirm(true)}>驳回建议</Button>}
        </div>
        {confirm && <div role="alertdialog" aria-label="驳回这条建议" className="space-y-1">
          <p>驳回后这条建议会离开待审列表，手稿和正文保持不变。</p>
          <Button variant="quiet" disabled={busy} onClick={() => setConfirm(false)}>取消</Button>
          <Button variant="secondary" disabled={busy} onClick={() => void act('reject')}>确认驳回</Button>
        </div>}
      </div>}
    </section>
  );
}
