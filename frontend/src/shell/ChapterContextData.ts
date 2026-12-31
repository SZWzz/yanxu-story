import {
  fetchBlueprintCurrent, fetchChapterCognitionGaps, fetchLatestSeamReview,
} from '../features/blueprint/services';
import type { BlueprintCurrent, ChapterBlueprintContent } from '../features/blueprint/types';
import { plotApi } from '../features/plot/services';
import { hasUnknownOutcome, plotAuditLabel, plotStatusLabels, type PlotGraph } from '../features/plot/types';
import {
  storyEntityKindLabel, storyEntityStatusLabel, storyRelationTypeLabel, storyThreadStatusLabel,
} from '../features/story/storyLabels';
import { continuitySourceKindLabel, continuityStatusLabel, errorCodeLabel, runStatusLabel } from '../lib/authorLabels';
import {
  fetchCharacterProfile, fetchEntity, fetchLatestNarrativeReviewReport, fetchRelationships,
  fetchThreadNodes, fetchThreadPayoffStatus, type StoryChapterRow,
} from '../services/story';

export interface ContextRow {
  label: string;
  detail?: string;
  entityId?: string;
  nodeId?: string;
  path?: string;
}

export interface ContextGroup {
  rows: ContextRow[];
  notices: string[];
  caption?: string;
}

const group = (): ContextGroup => ({ rows: [], notices: [] });
const clean = (value: unknown) => typeof value === 'string' ? value.trim() : '';
const join = (...values: unknown[]) => values.map(clean).filter(Boolean).join(' · ');
const ids = (values: unknown[]) => [...new Set(values.map(clean).filter(Boolean))];
function field(section: ContextGroup, label: string, detail: unknown) {
  if (clean(detail)) section.rows.push({ label, detail: clean(detail) });
}

async function readPlot(chapter: StoryChapterRow, sessionId: string | null, graphId: string | undefined, signal: AbortSignal) {
  const api = plotApi(chapter.project_id, chapter.id);
  const graphs = (await api.list(signal)).filter(g => g.status !== 'canceled');
  const own = graphs.filter(g => !g.session_id || g.session_id === sessionId);
  const target = graphs.find(g => g.id === graphId) ?? own.find(g => g.status !== 'applied')
    ?? graphs.find(g => g.status !== 'applied') ?? own[0] ?? graphs[0];
  if (!target || signal.aborted) return;
  const graph = await api.read(target.id, signal);
  if (graph.id !== target.id || graph.project_id !== chapter.project_id || graph.chapter_id !== chapter.id) {
    throw new Error('剧情图与当前章节不匹配');
  }
  return graph;
}

function projectGoals(chapter: StoryChapterRow, plan?: ChapterBlueprintContent) {
  const section = group();
  field(section, '目的', plan?.purpose);
  // Old chapters may contain plain strings that the blueprint projection omits as invalid_goal.
  const contract = chapter.contract?.goals;
  const goals = new Set((plan?.goals ?? []).map(goal => clean(goal?.text)).filter(Boolean));
  for (const goal of Array.isArray(contract) ? contract : []) {
    const text = clean(typeof goal === 'string' ? goal : goal?.text);
    if (text) goals.add(text);
  }
  for (const [index, text] of [...goals].entries()) field(section, goals.size > 1 ? '目标 ' + (index + 1) : '目标', text);
  field(section, '大纲', plan?.outline?.map(beat => beat.text).filter(Boolean).join(' → '));
  field(section, '冲突', plan?.conflict_and_emotion);
  field(section, '结尾', plan?.continuity?.exit_state?.hook ?? plan?.scene_beats?.at(-1)?.hook_label);
  const summary = clean(plan?.summary) || clean(chapter.contract?.summary);
  if (!section.rows.some(row => row.detail === summary)) field(section, '摘要', summary);
  return section;
}

function projectScenes(graph?: PlotGraph, plan?: ChapterBlueprintContent) {
  const section = group();
  const route = graph?.routes.find(r => r.id === graph.selected_route_id);
  const nodes = new Map(graph?.nodes.map(node => [node.id, node]));
  const ordered = route ? route.node_ids.flatMap(id => nodes.get(id) ?? []) : [];
  if (graph) {
    section.caption = join(route?.title || graph.title,
      hasUnknownOutcome(graph) ? plotStatusLabels.outcome_unknown : plotStatusLabels[graph.status]);
    if (!route || ordered.length !== route.node_ids.length) section.notices.push('当前剧情路线不完整，请在剧情图核对。');
    for (const node of ordered) {
      section.rows.push({ label: node.title, detail: join(node.goal, node.obstacle, node.action, node.outcome), nodeId: node.id });
    }
  }
  if (!section.rows.length && plan?.scene_beats?.length) {
    section.caption = '蓝图场景';
    for (const beat of plan.scene_beats) {
      section.rows.push({ label: beat.title, detail: join(beat.action, beat.outcome, beat.emotion) });
    }
  }
  return { scenes: section, ordered };
}

export async function readChapterContext(
  chapter: StoryChapterRow, directory: StoryChapterRow[], sessionId: string | null,
  graphId: string | undefined, signal: AbortSignal,
) {
  const [blueprint, plot] = await Promise.allSettled([
    fetchBlueprintCurrent(chapter.project_id, 'chapter:' + chapter.id, signal),
    readPlot(chapter, sessionId, graphId, signal),
  ]);
  const current = blueprint.status === 'fulfilled' && blueprint.value.kind === 'ok' ? blueprint.value.value : undefined;
  const scoped = current?.project_id === chapter.project_id && current.scope?.kind === 'chapter'
    && current.scope.chapter_id === chapter.id && current.content?.kind === 'chapter' ? current : undefined;
  const stale = scoped?.chapter_revision_id && scoped.chapter_revision_id !== chapter.current_revision_id;
  const source = stale ? undefined : scoped;
  const plan = source?.content.kind === 'chapter' ? source.content : undefined;
  const graph = plot.status === 'fulfilled' ? plot.value : undefined;
  const goals = projectGoals(chapter, plan);
  if (stale) goals.notices.push('蓝图与正文版本不一致，请刷新本章。');
  else if (!source) goals.notices.push('本章蓝图读取失败，请刷新重试。');
  if (source?.alignment === 'external-change') goals.notices.push('蓝图来源已变化，请核对当前安排。');
  const { scenes, ordered } = projectScenes(graph, plan);
  if (plot.status === 'rejected') scenes.notices.push('剧情图读取失败，请刷新重试。');
  const handoff = source?.predecessor_handoff;
  const previous = source?.continuity_status?.state === 'no_predecessor' ? undefined
    : handoff?.chapter_id ? directory.find(row => row.id === handoff.chapter_id)
    : directory[directory.indexOf(chapter) - 1];
  const pov = plan?.pov_entity_id ?? chapter.pov_entity_id;
  const castIds = ids([pov, ...(plan?.participant_entity_ids ?? chapter.participant_entity_ids ?? []),
    ...plan?.scene_beats?.map(beat => beat.active_entity_id) ?? [], ...ordered.flatMap(node => node.actor_ids ?? [])]);
  return { chapter, previous, plan, source, graph, goals, scenes, ordered, pov, castIds };
}
export type ChapterContext = Awaited<ReturnType<typeof readChapterContext>>;

export function handoffGroup({ source, previous, plan }: ChapterContext) {
  const section = group();
  const handoff = source?.predecessor_handoff;
  if (previous) section.rows.push({ label: previous.title, detail: clean(previous.contract?.summary), path: previous.note_path });
  if (handoff?.settlement_stale || handoff?.settlement_freshness?.state === 'stale') {
    section.notices.push('前章回顾已过期，请核对原文。');
  } else if (handoff?.available) {
    section.caption = continuitySourceKindLabel(handoff.source_kind);
    field(section, '章末', join(handoff.exit_state?.time_anchor, handoff.exit_state?.location, handoff.exit_state?.hook));
    field(section, '新事实', handoff.new_facts?.join('、'));
    field(section, '未解决', handoff.exit_state?.open_threads?.join('、'));
  }
  field(section, '承接', plan?.continuity?.transition_note);
  field(section, '待续', plan?.continuity?.entry_state?.open_threads?.join('、'));
  return section;
}

// Bound fan-out even for chapters that mention the full cast. A partial read remains visible.
async function entities(section: ContextGroup, project: string, requested: string[]) {
  const limit = 8;
  if (requested.length > limit) section.notices.push('仅显示前 ' + limit + ' 项关联资料。');
  const items = await Promise.allSettled(requested.slice(0, limit).map(id => fetchEntity(project, id)));
  const records = items.flatMap((result, i) => result.status === 'fulfilled' && result.value.kind === 'ok'
    && result.value.entity.project_id === project && result.value.entity.id === requested[i] ? [result.value.entity] : []);
  if (items.length !== records.length) section.notices.push('部分关联资料读取失败。');
  return records;
}

export async function readCast({ chapter, castIds, pov }: ChapterContext, signal: AbortSignal) {
  const section = group();
  const project = chapter.project_id;
  const characters = (await entities(section, project, castIds)).filter(entity => entity.kind === 'character');
  if (signal.aborted || !characters.length) return section;
  const names = new Map(characters.map(character => [character.id, character.name]));
  const [profiles, links] = await Promise.all([
    Promise.allSettled(characters.map(character => fetchCharacterProfile(project, character.id))),
    names.size > 1 ? fetchRelationships(project, { limit: 200 }).catch(() => undefined) : undefined,
  ]);
  if (names.size > 1 && links?.kind !== 'ok') section.notices.push('人物关系读取失败。');
  if (links?.kind === 'ok' && links.hasMore) section.notices.push('仅匹配前 200 条关系记录。');
  characters.forEach((entity, index) => {
    const profile = profiles[index];
    const result = profile.status === 'fulfilled' ? profile.value : undefined;
    const valid = result?.kind === 'ok' && result.profile.entity_id === entity.id ? result.profile.profile : undefined;
    if (!valid && result?.kind !== 'not-found') section.notices.push(entity.name + '的档案读取失败。');
    const relationships = links?.kind === 'ok' ? links.relationships.flatMap(link => {
      const other = names.get(link.target_entity_id);
      return link.project_id === project && link.source_entity_id === entity.id && other && link.status === 'active'
        ? [other + '（' + storyRelationTypeLabel(link.relation_type) + '）'] : [];
    }) : [];
    section.rows.push({ label: join(entity.name, entity.id === pov ? '视角' : '', storyEntityStatusLabel(entity.status)),
      detail: join(valid?.goals || entity.summary, ...relationships), entityId: entity.id });
  });
  return section;
}

export async function readWorld({ chapter, plan, ordered, castIds }: ChapterContext) {
  const section = group();
  const entry = plan?.continuity?.entry_state;
  field(section, '地点', ids([entry?.location, ...ordered.map(node => node.location)]).join(' → '));
  field(section, '时间', ids([entry?.time_anchor, ...ordered.map(node => node.time_anchor)]).join(' → '));
  const requested = ids([...(plan?.mentioned_entity_ids ?? []),
    ...plan?.references?.filter(ref => ref.kind === 'entity').map(ref => ref.id) ?? []]).filter(id => !castIds.includes(id));
  for (const entity of await entities(section, chapter.project_id, requested)) {
    section.rows.push({ label: join(entity.name, storyEntityKindLabel(entity.kind)), detail: entity.summary, entityId: entity.id });
  }
  return section;
}

export async function readThreads({ chapter, plan, ordered }: ChapterContext, signal: AbortSignal) {
  const section = group();
  const notes = new Map(plan?.thread_plans?.map(item => [item.thread_id, item.note]));
  const requested = new Set([...notes.keys(), ...ordered.map(node => node.thread_id),
    ...plan?.references?.filter(ref => ref.kind === 'thread').map(ref => ref.id) ?? []]);
  const result = await fetchThreadPayoffStatus(chapter.project_id, chapter.id);
  if (signal.aborted) return section;
  if (result.kind !== 'ok' || result.status.chapter_id !== chapter.id || result.status.project_id !== chapter.project_id) {
    section.notices.push('伏笔进度读取失败。');
  } else {
    const labels = { overdue: '已逾期', approaching: '临近回收', on_track: '计划中', settled: '已结束', unscheduled: '未排期' };
    const local = result.status.items.filter(item => requested.has(item.thread_id));
    const history = new Map<string, string>();
    if (local.length > 8) section.notices.push('仅展开前 8 条本章伏笔的节点记录。');
    await Promise.all(local.slice(0, 8).map(async item => {
      const id = item.thread_id;
      const result = await fetchThreadNodes(chapter.project_id, id).catch(() => undefined);
      if (result?.kind !== 'ok') {
        section.notices.push('《' + item.title + '》的节点读取失败。');
        return;
      }
      if (result.hasMore) section.notices.push('《' + item.title + '》仅显示前 50 个节点中的记录。');
      const nodes = result.nodes.filter(node => node.project_id === chapter.project_id && node.thread_id === id);
      const plant = nodes.find(node => node.stage === 'plant' && node.occurrence === 'occurred');
      const payoff = nodes.find(node => node.stage === 'payoff' && node.occurrence === 'occurred')
        ?? nodes.find(node => node.stage === 'payoff' && node.occurrence === 'planned');
      history.set(id, join(plant && join('已埋', plant.note),
        payoff && join(payoff.occurrence === 'occurred' ? '已回收' : '待回收', payoff.note)));
    }));
    for (const item of result.status.items) {
      const related = requested.has(item.thread_id);
      if (!related && !['overdue', 'approaching'].includes(item.urgency_status)) continue;
      section.rows.push({ label: item.title, detail: join(related ? '本章' : '全书', storyThreadStatusLabel(item.status),
        labels[item.urgency_status], notes.get(item.thread_id), history.get(item.thread_id)) });
      notes.delete(item.thread_id);
    }
  }
  for (const note of notes.values()) field(section, '伏笔安排', note);
  return section;
}

function timeline(section: ContextGroup, source?: BlueprintCurrent) {
  const state = source?.continuity_status;
  if (state && state.state !== 'no_predecessor') {
    field(section, '时间与衔接', join(continuityStatusLabel(state.state), ...state.warnings));
  }
}

async function plotChecks(graph: PlotGraph, signal: AbortSignal) {
  const section = group();
  for (const issue of graph.issues) field(section, '剧情图', issue.message);
  if (graph.audit_status !== 'completed' || graph.status === 'stale' || hasUnknownOutcome(graph)) {
    const notice = plotAuditLabel(graph);
    if (notice) section.notices.push('剧情图' + notice);
    return section;
  }
  const audit = await plotApi(graph.project_id, graph.chapter_id).audit(graph.id, signal).catch(() => undefined);
  if (!audit || audit.graph_id !== graph.id) section.notices.push('剧情图审查读取失败。');
  else if (audit.status !== 'completed' || audit.revision !== graph.revision || (graph.audit_id && audit.id !== graph.audit_id)) {
    section.notices.push('剧情图审查已变化，请刷新本章。');
  } else {
    const roles = { logic: '逻辑', continuity: '衔接', pacing: '节奏' };
    for (const issue of audit.issues) {
      const node = graph.nodes.find(item => item.id === issue.node_id);
      section.rows.push({ label: join(roles[issue.role], node?.title), detail: issue.message, nodeId: node?.id });
    }
  }
  return section;
}

export async function readChecks({ chapter, previous, source, graph }: ChapterContext, signal: AbortSignal) {
  const section = group();
  const { project_id: project, id, current_revision_id: revision } = chapter;
  const [seam, cognition, review, plot] = await Promise.all([
    fetchLatestSeamReview(project, id, signal, previous?.id).catch(() => undefined),
    fetchChapterCognitionGaps(project, { chapterId: id }, signal).catch(() => undefined),
    fetchLatestNarrativeReviewReport(project, id).catch(() => undefined),
    graph ? plotChecks(graph, signal) : group(),
  ]);
  timeline(section, source);
  const report = seam?.kind === 'ok' ? seam.value.seam_review : undefined;
  if (report === undefined || (report && (report.chapter_id !== id || (previous && report.prev_chapter_id !== previous.id)))) {
    section.notices.push('衔接检查读取失败。');
  } else if (report) {
    if ((report.freshness && report.freshness.state !== 'fresh') || (report.curr_chapter_revision_id || report.chapter_revision_id) !== revision
      || (report.prev_chapter_revision_id && previous?.current_revision_id !== report.prev_chapter_revision_id)) {
      section.notices.push('衔接检查已过期或版本无法核对。');
    } else {
      const findings = report.findings.filter(item => !item.waived);
      field(section, '章节衔接', findings.map(f => f.message).join('、') || '上次检查未留下待处理项');
    }
  } else field(section, '章节衔接', '暂无检查记录');
  if (cognition?.kind !== 'ok' || cognition.value.project_id !== project || cognition.value.chapter_id !== id) {
    section.notices.push('人物认知读取失败。');
  } else {
    const gaps = cognition.value.items.filter(item => item.has_gap);
    if (!gaps.length) field(section, '人物认知', '暂无已记录的认知差异');
    for (const item of gaps) field(section, '认知差异', join(item.record_label, ...item.hints.map(h => h.entity_name + ' ' + h.stance_label)));
  }
  const audit = review?.kind === 'ok' ? review.projection : undefined;
  if (review?.kind === 'not-found' || (audit && !audit.run)) field(section, '正文审阅', '暂无审阅记录');
  else if (!audit || audit.chapter.id !== id) section.notices.push('正文审阅读取失败。');
  else if (audit.source_kind === 'candidate_review') section.notices.push('最近审阅针对候选稿，未用于正文。');
  else if (audit.run?.status !== 'succeeded') {
    const status = audit.run?.status === 'expired' ? '已过期' : runStatusLabel(audit.run?.status);
    section.notices.push(join('正文审阅', status, audit.run?.error_code && errorCodeLabel(audit.run.error_code)));
  } else if ((audit.goal_report && (audit.goal_report.freshness?.state !== 'fresh'
      || audit.goal_report.chapter_id !== id || audit.goal_report.chapter_revision_id !== revision))
    || (audit.base_revision_id ?? audit.goal_report?.chapter_revision_id) !== revision) {
    section.notices.push('正文审阅已过期或版本无法核对。');
  } else {
    field(section, '正文与设定', audit.findings.map(f => f.message).join('、') || '上次审阅未记录问题');
  }
  section.rows.push(...plot.rows);
  section.notices.push(...plot.notices);
  section.caption = '仅读取已有记录';
  return section;
}
