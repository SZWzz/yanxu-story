import type { RecoveryStore } from '../../domain/recovery';
import { newOperationId } from '../../lib/operationId';
import { plotGeneration, recoveryStore } from '../../services/recovery';
import { usePlotNavigation } from '../plotNavigation';
import { contentOf } from './editor';
import { isContent, PlotError, type PlotApi, type PlotCommand } from './services';
import { hasUnknownOutcome, type PlotContent, type PlotGraph } from './types';

interface Pending {
  id: string;
  kind: PlotCommand['kind'];
  newerEdits: boolean;
  command: PlotCommand;
  revision: number;
}

interface Draft {
  revision: number;
  fingerprint: string;
  content: PlotContent;
  pending: Pending | null;
}

interface Snapshot {
  graph: PlotGraph;
  content: PlotContent;
  dirty: boolean;
  busy: PlotCommand['kind'] | 'read' | null;
  pending: Pending | null;
  recovery: Draft | null;
  error: PlotError | null;
  warning: string;
  latest: PlotGraph | null;
  retryable: boolean;
  canUndo: boolean;
  canRedo: boolean;
}

const blocked = () => new PlotError('refused', '请先完成输入、保存修改并核对当前版本。');

/** 一个实例只编辑一张图。画布、列表、对话和确认按钮共用同一个串行保存队列。 */
export class PlotBuffer {
  private state: Snapshot;
  private listeners = new Set<() => void>();
  private past: PlotContent[] = [];
  private future: PlotContent[] = [];
  private storage = Promise.resolve();
  private inFlight?: Promise<void>;
  private group = '';
  private key: string;
  private prefix: string;
  private generation: number;
  composing = false;

  constructor(graph: PlotGraph, readonly api: PlotApi, private store: RecoveryStore = recoveryStore) {
    // 每个打开的副本单独持有一条记录。另一个窗口的晚到回执不能删除本窗口的草稿。
    this.prefix = 'plot:' + JSON.stringify([graph.chapter_id, graph.id]) + ':';
    this.generation = plotGeneration(graph.project_id);
    this.key = this.prefix + newOperationId();
    this.state = {
      graph, content: contentOf(graph), dirty: false, busy: null, pending: null, recovery: null,
      error: null, warning: '', canUndo: false, canRedo: false, latest: null, retryable: false,
    };
  }

  snapshot = () => this.state;

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };

  private update(changes: Partial<Snapshot>, persist = false) {
    this.state = { ...this.state, ...changes, canUndo: !!this.past.length, canRedo: !!this.future.length };
    if (persist) this.persist();
    this.listeners.forEach(listener => listener());
  }

  private persist() {
    const { graph, content, dirty, pending } = this.state;
    const draft: Draft = { revision: graph.revision, content, pending, fingerprint: graph.content_hash };
    this.storage = this.storage.then(() => this.generation !== plotGeneration(graph.project_id) ? undefined : dirty || pending
      ? this.store.save({
        kind: 'plot', projectId: graph.project_id, chapterId: graph.chapter_id, documentId: this.key,
        path: '', draft: JSON.stringify(draft), baseFingerprint: graph.content_hash, savedAt: new Date().toISOString(),
      })
      : this.store.remove(graph.project_id, this.key)
    ).catch(() => this.update({ warning: '无法保存本机恢复副本，请在离开前确认已保存。' }));
  }

  persisted() { return this.storage; }

  async loadRecovery() {
    const { graph } = this.state;
    try {
      const records = await this.store.list(graph.project_id);
      const record = records.filter(r => r.kind === 'plot' && r.projectId === graph.project_id &&
        r.chapterId === graph.chapter_id && r.documentId.startsWith(this.prefix))
        .sort((a, b) => b.savedAt.localeCompare(a.savedAt))[0];
      if (!record) return;
      const draft = JSON.parse(record.draft) as Draft;
      if (!Number.isInteger(draft.revision) || !isContent(draft.content) || draft.fingerprint !== record.baseFingerprint) throw blocked();
      this.key = record.documentId;
      if (draft.pending) {
        this.update({ pending: draft.pending, content: draft.content, dirty: draft.pending.kind === 'save' });
      } else {
        this.update({ recovery: draft });
      }
    } catch {
      this.update({ warning: '本机恢复副本读取失败，请在离开前确认已保存。' });
    }
  }

  restore() {
    const { recovery, graph } = this.state;
    if (!recovery || recovery.revision !== graph.revision || recovery.fingerprint !== graph.content_hash) return;
    this.update({ recovery: null });
    this.edit(recovery.content);
  }

  discard() {
    this.past = [];
    this.future = [];
    this.update({ recovery: null, dirty: false, error: null, latest: null, content: contentOf(this.state.graph) }, true);
  }

  edit(content: PlotContent, group = '') {
    const state = this.state;
    if (hasUnknownOutcome(state.graph) || state.content === content || state.recovery || (state.pending && !state.busy)
      || (state.busy && state.busy !== 'save')) return;
    if (!group || this.group !== group) this.past = [...this.past.slice(-49), state.content];
    this.group = group;
    this.future = [];
    this.changed(content);
  }

  private changed(content: PlotContent) {
    const { pending, error } = this.state;
    this.update({
      content: contentOf(content), dirty: true,
      pending: pending && { ...pending, newerEdits: true },
      error: error?.kind === 'conflict' ? error : null,
    }, !this.composing);
  }

  endInput() {
    this.composing = false;
    if (this.state.dirty) this.persist();
  }

  undo() {
    const previous = this.past.pop();
    if (!previous) return;
    this.group = '';
    this.future.push(this.state.content);
    this.changed(previous);
  }

  redo() {
    const next = this.future.pop();
    if (!next) return;
    this.group = '';
    this.past.push(this.state.content);
    this.changed(next);
  }

  /** 外部事件只能刷新干净版本。编辑中由下一次 CAS 写入检测并发。 */
  refresh(graph: PlotGraph) {
    const state = this.state;
    if (state.dirty || state.pending || state.busy || state.recovery || state.graph.id !== graph.id
      || graph.revision < state.graph.revision) return;
    if (graph.revision !== state.graph.revision) {
      this.past = [];
      this.future = [];
    }
    this.update({ graph, content: contentOf(graph), error: null, latest: null });
  }

  async compareLatest() {
    const { graph } = this.state;
    try {
      const latest = await this.api.read(graph.id);
      if (this.state.error?.kind === 'conflict') this.update({ latest });
    } catch {
      this.update({ warning: '无法读取新版本，请检查连接后再比较。' });
    }
  }

  private async write(command: PlotCommand, retry?: Pending) {
    const { graph, content } = this.state;
    if (plotGeneration(graph.project_id) !== this.generation) throw blocked();
    const id = retry?.id ?? newOperationId();
    this.group = '';
    this.update({
      busy: command.kind, pending: retry ?? { id, kind: command.kind, newerEdits: false, command, revision: graph.revision },
      error: null, retryable: false,
    }, true);
    try {
      const next = await this.api.write(graph, id, command);
      const changed = !!retry?.newerEdits || this.state.content !== content;
      if (command.kind === 'resolve' && command.accept) {
        this.past.push(content);
        this.future = [];
      }
      this.update({
        busy: null, pending: null, graph: next, dirty: changed,
        content: changed ? this.state.content : contentOf(next),
      }, true);
      if (command.kind !== 'confirm') usePlotNavigation.getState().reload();
    } catch (cause) {
      const error = cause instanceof PlotError ? cause : new PlotError('unknown', '连接中断，请先核对修改是否已保存。');
      this.update({ error, busy: null, pending: error.kind === 'unknown' ? this.state.pending : null }, true);
      throw error;
    }
  }

  async flush(): Promise<number> {
    for (;;) {
      if (this.composing) throw blocked();
      if (this.inFlight) {
        await this.inFlight;
        continue;
      }
      const { graph, content, dirty, pending, recovery, busy, error } = this.state;
      if (pending || recovery || busy || error?.kind === 'conflict' || hasUnknownOutcome(graph)) throw blocked();
      if (!dirty) return graph.revision;
      this.inFlight = this.write({ kind: 'save', content }).finally(() => { this.inFlight = undefined; });
      await this.inFlight;
    }
  }

  async command(request: PlotCommand) {
    const { pending, recovery, dirty, busy, error } = this.state;
    if (this.composing || pending || recovery || dirty || busy || error?.kind === 'conflict') throw blocked();
    if (hasUnknownOutcome(this.state.graph) && (request.kind !== 'save' || !request.rebind)) throw blocked();
    await this.write(request);
  }

  /** 结果未知先读取原回执。若此后还有本地编辑，不能用回执擦除它们。 */
  async reconcile() {
    const { pending, graph, content } = this.state;
    if (!pending || this.state.busy) return;
    this.update({ busy: 'read' });
    try {
      const receipt = await this.api.operation(pending.id);
      if (receipt.graphId !== graph.id) throw blocked();
      const latest = await this.api.read(graph.id);
      if (latest.revision < receipt.revision) throw blocked();
      const dirty = pending.newerEdits;
      const error = dirty && latest.revision !== receipt.revision
        ? new PlotError('conflict', '核对后发现其他修改，请另存本地版本。') : null;
      this.update({
        busy: null, pending: null, graph: latest, content: dirty ? content : contentOf(latest), dirty, error,
      }, true);
      if (pending.kind !== 'confirm') usePlotNavigation.getState().reload();
    } catch (cause) {
      const retryable = cause instanceof PlotError && cause.kind === 'missing' && graph.revision === pending.revision;
      this.update({
        busy: null, retryable,
        error: new PlotError('unknown', retryable ? '查不到这次保存的记录。可以重试原来的操作。' : '暂时无法确认是否保存成功，请稍后再核对。'),
      });
    }
  }

  async retry() {
    const { pending, busy, retryable, graph } = this.state;
    if (!pending || !retryable || busy || pending.revision !== graph.revision) throw blocked();
    await this.write(pending.command, pending);
  }
}
