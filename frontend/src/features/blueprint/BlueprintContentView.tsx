import { useId, useLayoutEffect, useRef, useState, type ReactNode, type Ref } from 'react';
import { Button } from '../../components/ui/Button';
import { SegmentedControl } from '../../components/ui/SegmentedControl';
import {
  antiAiStrictnessLabel,
  continuitySourceKindLabel,
  continuityStatusLabel,
  continuityTransitionModeLabel,
  povDistanceLabel,
  sceneTypeLabel,
  sentenceRhythmLabel,
} from '../../lib/authorLabels';
import type {
  BlueprintContent,
  BlueprintContinuityStatus,
  BlueprintPredecessorHandoff,
} from './types';

export function BlueprintFieldGroup({ name, hint, children, id, sectionRef }: { name: string; hint: string; children: ReactNode; id?: string; sectionRef?: Ref<HTMLElement> }) {
  return (
    <section id={id} ref={sectionRef} tabIndex={-1} aria-label={name} className="flex min-w-0 flex-col gap-2">
      <header className="flex min-h-5 flex-wrap items-center gap-2">
        <h3 className="text-ui font-medium text-ink-2">{name}</h3>
        <span className="text-meta text-ink-3">{hint}</span>
      </header>
      <div className="grid min-w-0 gap-3">{children}</div>
    </section>
  );
}

function Field({ label, value, children, full }: { label: string; value?: string; children?: ReactNode; full?: boolean }) {
  const id = useId();
  const [expanded, setExpanded] = useState(false);
  const body = useRef<HTMLElement>(null);
  const [overflowing, setOverflowing] = useState(false);
  useLayoutEffect(() => {
    const element = body.current;
    if (!element || full) return;
    const measure = () => {
      if (!expanded) setOverflowing(element.scrollHeight > element.clientHeight + 1);
    };
    measure();
    if (typeof ResizeObserver !== 'undefined') {
      const observer = new ResizeObserver(measure);
      observer.observe(element);
      return () => observer.disconnect();
    }
    window.addEventListener('resize', measure);
    return () => window.removeEventListener('resize', measure);
  }, [value, children, full, expanded]);
  const collapsible = !full && (overflowing || expanded);
  return (
    <div className="flex min-w-0 flex-col gap-1 border-b border-line-soft pb-3 last:border-b-0 last:pb-0">
      <dt className="text-meta font-medium text-ink-3">{label}</dt>
      <dd ref={body} id={id} className={`whitespace-pre-wrap break-words [overflow-wrap:anywhere] text-body ${value || children ? 'text-ink' : 'text-ink-3'} ${!full && !expanded ? 'line-clamp-4' : ''}`}>
        {children ?? (value || '未填写')}
      </dd>
      {collapsible ? <Button
        size="sm" variant="quiet" className="mt-1 min-h-11 self-start px-0 text-ink-2 sm:min-h-8"
        aria-expanded={expanded} aria-controls={id}
        onClick={() => setExpanded((current) => !current)}
      >{expanded ? '收起' : '展开'}{label}</Button> : null}
    </div>
  );
}

/** Figma 的分组阅读面；所有文字来自当前服务端蓝图，不补造示例内容。 */
export function BlueprintContentView({
  content,
  actors = [],
  threads = [],
  predecessorHandoff,
  continuityStatus,
}: {
  content: BlueprintContent;
  actors?: ReadonlyArray<{ id: string; name: string }>;
  threads?: ReadonlyArray<{ id: string; title: string }>;
  predecessorHandoff?: BlueprintPredecessorHandoff | null;
  continuityStatus?: BlueprintContinuityStatus | null;
}) {
  const id = useId();
  const [mode, setMode] = useState<'overview' | 'full'>('overview');
  const navigation = useRef<HTMLElement>(null);
  const sections = useRef<(HTMLElement | null)[]>([]);
  const full = mode === 'full';
  const names = content.kind === 'book' ? ['立意', '故事', '执行'] : ['本章目标', '怎么写', '备注'];
  const groupProps = (index: number) => ({ id: `${id}-group-${index}`, sectionRef: (element: HTMLElement | null) => { sections.current[index] = element; } });
  const actorNameMap = new Map(actors.map((actor) => [actor.id, actor.name] as const));
  const threadTitleMap = new Map(threads.map((thread) => [thread.id, thread.title] as const));
  const resolveActor = (actorId: string) => actorNameMap.get(actorId) ?? (/^ent_/.test(actorId) ? '未命名人物' : actorId);
  const resolveThread = (threadId: string) => threadTitleMap.get(threadId) ?? (/^thread_/.test(threadId) ? '未命名故事线' : threadId);
  return (
    <div className="flex min-w-0 flex-col gap-5" data-testid={content.kind === 'book' ? 'book-blueprint-fields' : 'chapter-blueprint-fields'}>
      <nav ref={navigation} aria-label="蓝图阅读导航" className="sticky top-0 z-10 flex min-w-0 flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-line-soft bg-surface py-2">
        <div className="flex min-w-0 flex-wrap gap-2">
          {names.map((name, index) => <Button
            key={name} size="sm" variant="quiet"
            className="min-h-11 rounded-chip bg-inset px-2.5 text-ink-2 hover:bg-hover-2 sm:min-h-8"
            aria-label={`定位${name}`} aria-controls={`${id}-group-${index}`}
            onClick={() => {
              const target = sections.current[index];
              if (!target) return;
              target.style.scrollMarginTop = `${(navigation.current?.offsetHeight ?? 0) + 16}px`;
              target.scrollIntoView({ block: 'start', behavior: 'auto' });
              target.focus({ preventScroll: true });
            }}
          >{name}</Button>)}
        </div>
        <span className="flex items-center gap-2">
          <span className="text-meta text-ink-3">显示</span>
          <SegmentedControl ariaLabel="蓝图阅读显示" options={['overview', 'full'] as const} labels={{ overview: '概览', full: '全文' }} value={mode} onChange={setMode} className="h-12 sm:h-8" />
        </span>
      </nav>
      {content.kind === 'book' ? <>
        <BlueprintFieldGroup {...groupProps(0)} name="立意" hint="这本书要说什么">
          <dl className="grid gap-3"><Field label="创作前提" value={content.premise} full={full} /><Field label="主题" value={content.themes} full={full} /></dl>
        </BlueprintFieldGroup>
        <BlueprintFieldGroup {...groupProps(1)} name="故事" hint="发生了什么">
          <dl className="grid gap-3"><Field label="故事梗概" value={content.synopsis} full={full} /><Field label="整体结构" value={content.structure} full={full} /></dl>
        </BlueprintFieldGroup>
        <BlueprintFieldGroup {...groupProps(2)} name="执行" hint="怎么写">
          <dl className="grid gap-3">
            <Field label="风格要求" value={content.style_requirements} full={full} />
            <Field label="作者备注" value={content.author_notes} full={full} />
            {content.style_profile ? (
              <Field label="编译文风引擎参数" full={full}>
                <span className="text-ui text-ink-2">
                  视角距离：{povDistanceLabel(content.style_profile.pov_distance)} · 节奏：
                  {sentenceRhythmLabel(content.style_profile.sentence_rhythm)} · 场景子集：
                  {sceneTypeLabel(content.style_profile.default_scene_type)} · AI 腔抑制：
                  {antiAiStrictnessLabel(content.style_profile.anti_ai_strictness)}
                </span>
              </Field>
            ) : null}
            {content.reference_isolation && content.reference_isolation.forbidden_proper_nouns.length > 0 ? (
              <Field label="参考专名隔离词表" full={full}>
                <span className="text-ui text-ink-2">
                  {content.reference_isolation.template_name ? `模板「${content.reference_isolation.template_name}」 · ` : ''}
                  禁混入 {content.reference_isolation.forbidden_proper_nouns.length} 项：
                  {content.reference_isolation.forbidden_proper_nouns.join('、')}
                </span>
              </Field>
            ) : null}
          </dl>
        </BlueprintFieldGroup>
      </> : <>
      <BlueprintFieldGroup {...groupProps(0)} name="本章目标" hint="这一章要完成什么">
        <dl className="grid gap-3">
          <Field label="本章目的" value={content.purpose} full={full} />
          {content.goals.length ? <Field label="目标清单" full={full}><ul className="list-disc space-y-1 pl-5">{content.goals.map((goal) => <li key={goal.id}>{goal.text}</li>)}</ul></Field> : null}
          <Field label="冲突与情绪要求" value={content.conflict_and_emotion} full={full} />
        </dl>
      </BlueprintFieldGroup>
      <BlueprintFieldGroup {...groupProps(1)} name="怎么写" hint="从哪开始、怎么走">
        <dl className="grid gap-3">
          <Field label="走向说明" value={content.direction} full={full} />
          {content.outline.length ? <Field label="本章大纲" full={full}><ol className="list-decimal space-y-1 pl-5">{content.outline.map((beat) => <li key={beat.id}>{beat.text}</li>)}</ol></Field> : null}
          {content.pov_entity_id ? (
            <Field label="视角人物" value={resolveActor(content.pov_entity_id)} full={full} />
          ) : null}
          {content.participant_entity_ids.length ? (
            <Field
              label="出场人物"
              value={content.participant_entity_ids.map(resolveActor).join('、')}
              full={full}
            />
          ) : null}
          {content.thread_plans.length ? (
            <Field label="故事线计划" full={full}>
              <ul className="list-disc space-y-1 pl-5">
                {content.thread_plans.map((plan, index) => (
                  <li key={`${plan.thread_id}-${index}`}>
                    <strong>{resolveThread(plan.thread_id)}</strong>
                    {plan.note ? `：${plan.note}` : ''}
                  </li>
                ))}
              </ul>
            </Field>
          ) : null}
          {content.scene_beats?.length ? (
            <Field label="微观节拍（Scene Beats）" full={full}>
              <ol className="list-decimal space-y-2 pl-5">
                {content.scene_beats.map((beat) => (
                  <li key={beat.id}>
                    <strong>{beat.title || beat.beat_kind}</strong>
                    {beat.hook_label ? <span className="ml-2 text-meta text-orange">[{beat.hook_label}]</span> : null}
                    {beat.subtext ? <div className="text-meta text-ink-2">{beat.subtext}</div> : null}
                  </li>
                ))}
              </ol>
            </Field>
          ) : null}
          {content.continuity
            || continuityStatus?.state === 'predecessor_changed'
            || continuityStatus?.state === 'settlement_updated' ? (
            <Field label="跨章承接" full={full}>
              <div className="grid gap-2 text-ui text-ink-2">
                {continuityStatus?.state === 'predecessor_changed'
                  || continuityStatus?.state === 'settlement_updated' ? (
                  <p role="alert" data-testid="continuity-stale-banner" className="text-meta font-medium text-orange">
                    {continuityStatusLabel(continuityStatus.state)}：{continuityStatus.reason}
                  </p>
                ) : continuityStatus?.state && continuityStatus.state !== 'no_predecessor' ? (
                  <p className="text-meta text-ink-3">
                    承接状态：{continuityStatusLabel(continuityStatus.state)}
                    {predecessorHandoff?.available
                      ? ` · 上游：${predecessorHandoff.chapter_title || '上一章'}（${continuitySourceKindLabel(predecessorHandoff.source_kind)}）`
                      : ''}
                  </p>
                ) : null}
                {content.continuity ? (
                  <>
                    <p>
                      过渡方式：{continuityTransitionModeLabel(content.continuity.transition_mode)}
                      {content.continuity.transition_note ? `（${content.continuity.transition_note}）` : ''}
                    </p>
                    {content.continuity.entry_state ? (
                      <p>
                        入场：
                        {[
                          content.continuity.entry_state.time_anchor ? `时间「${content.continuity.entry_state.time_anchor}」` : '',
                          content.continuity.entry_state.location ? `地点「${content.continuity.entry_state.location}」` : '',
                          content.continuity.entry_state.emotional_state ? `情绪「${content.continuity.entry_state.emotional_state}」` : '',
                          content.continuity.entry_state.pov_knowledge?.length
                            ? `已知：${content.continuity.entry_state.pov_knowledge.join('；')}`
                            : '',
                          content.continuity.entry_state.open_threads?.length
                            ? `线索：${content.continuity.entry_state.open_threads.join('；')}`
                            : '',
                        ].filter(Boolean).join(' · ')}
                      </p>
                    ) : null}
                    {content.continuity.exit_state ? (
                      <p>
                        出口：
                        {[
                          content.continuity.exit_state.time_anchor ? `时间「${content.continuity.exit_state.time_anchor}」` : '',
                          content.continuity.exit_state.location ? `地点「${content.continuity.exit_state.location}」` : '',
                          content.continuity.exit_state.emotional_state ? `情绪「${content.continuity.exit_state.emotional_state}」` : '',
                          content.continuity.exit_state.hook ? `钩子「${content.continuity.exit_state.hook}」` : '',
                          content.continuity.exit_state.pov_knowledge?.length
                            ? `新增已知：${content.continuity.exit_state.pov_knowledge.join('；')}`
                            : '',
                          content.continuity.exit_state.open_threads?.length
                            ? `遗留线索：${content.continuity.exit_state.open_threads.join('；')}`
                            : '',
                        ].filter(Boolean).join(' · ')}
                      </p>
                    ) : null}
                  </>
                ) : null}
              </div>
            </Field>
          ) : null}
        </dl>
      </BlueprintFieldGroup>
      <BlueprintFieldGroup {...groupProps(2)} name="备注" hint="给自己看的"><dl><Field label="作者备注" value={content.author_notes} full={full} /></dl></BlueprintFieldGroup>
      </>}
    </div>
  );
}

export function bookFieldCount(content: BlueprintContent): number | null {
  return content.kind === 'book'
    ? [content.premise, content.themes, content.synopsis, content.structure, content.style_requirements, content.author_notes].filter((value) => value.trim()).length
    : null;
}
