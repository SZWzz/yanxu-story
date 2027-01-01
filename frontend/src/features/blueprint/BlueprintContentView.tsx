import { type ReactNode, type Ref } from 'react';
import {
  antiAiStrictnessLabel,
  beatKindLabel,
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

function hasText(value: string | undefined | null): value is string {
  return typeof value === 'string' && value.trim().length > 0;
}

function Field({ label, value, children }: { label: string; value?: string; children?: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-1 border-b border-line-soft pb-3 last:border-b-0 last:pb-0">
      <dt className="text-meta font-medium text-ink-3">{label}</dt>
      <dd className="whitespace-pre-wrap break-words [overflow-wrap:anywhere] text-body text-ink">
        {children ?? value}
      </dd>
    </div>
  );
}

/** 极简分组阅读面：全文直显、隐藏空字段；所有文字来自当前服务端蓝图，不补造示例内容。 */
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
  const actorNameMap = new Map(actors.map((actor) => [actor.id, actor.name] as const));
  const threadTitleMap = new Map(threads.map((thread) => [thread.id, thread.title] as const));
  const resolveActor = (actorId: string) => actorNameMap.get(actorId) ?? (/^ent_/.test(actorId) ? '未命名人物' : actorId);
  const resolveThread = (threadId: string) => threadTitleMap.get(threadId) ?? (/^thread_/.test(threadId) ? '未命名故事线' : threadId);

  if (content.kind === 'book') {
    const intentFields = [
      hasText(content.premise) ? <Field key="premise" label="创作前提" value={content.premise} /> : null,
      hasText(content.themes) ? <Field key="themes" label="主题" value={content.themes} /> : null,
    ].filter(Boolean);
    const storyFields = [
      hasText(content.synopsis) ? <Field key="synopsis" label="故事梗概" value={content.synopsis} /> : null,
      hasText(content.structure) ? <Field key="structure" label="整体结构" value={content.structure} /> : null,
    ].filter(Boolean);
    const executionFields = [
      hasText(content.style_requirements) ? <Field key="style_requirements" label="风格要求" value={content.style_requirements} /> : null,
      hasText(content.author_notes) ? <Field key="author_notes" label="作者备注" value={content.author_notes} /> : null,
      content.style_profile ? (
        <Field key="style_profile" label="文风偏好">
          <span className="text-ui text-ink-2">
            视角距离：{povDistanceLabel(content.style_profile.pov_distance)} · 节奏：
            {sentenceRhythmLabel(content.style_profile.sentence_rhythm)} · 适用场景：
            {sceneTypeLabel(content.style_profile.default_scene_type)} · AI 腔抑制：
            {antiAiStrictnessLabel(content.style_profile.anti_ai_strictness)}
          </span>
        </Field>
      ) : null,
      content.character_voice_cards?.length ? (
        <Field key="character_voice_cards" label="角色声音卡（旧版快照）">
          <p className="text-meta text-ink-3">当前写作使用人物资料中的说话方式。恢复蓝图不会修改人物资料。</p>
          <ul className="grid gap-2">
            {content.character_voice_cards.map((card, index) => (
              <li
                key={`${card.entity_id}-${index}`}
                className="grid gap-1 border-b border-line-soft pb-2 last:border-b-0 last:pb-0"
              >
                <div className="text-ui font-medium text-ink">{resolveActor(card.entity_id)}</div>
                {card.speech_traits ? <p className="text-ui text-ink-2">{card.speech_traits}</p> : null}
                {card.catchphrases?.length ? (
                  <p className="text-meta text-ink-3">口头禅：{card.catchphrases.join('、')}</p>
                ) : null}
                {card.taboo_phrases?.length ? (
                  <p className="text-meta text-ink-3">禁用表达：{card.taboo_phrases.join('、')}</p>
                ) : null}
              </li>
            ))}
          </ul>
        </Field>
      ) : null,
      content.reference_isolation && content.reference_isolation.forbidden_proper_nouns.length > 0 ? (
        <Field key="reference_isolation" label="参考专名隔离词表">
          <span className="text-ui text-ink-2">
            {content.reference_isolation.template_name ? `模板「${content.reference_isolation.template_name}」 · ` : ''}
            禁混入 {content.reference_isolation.forbidden_proper_nouns.length} 项：
            {content.reference_isolation.forbidden_proper_nouns.join('、')}
          </span>
        </Field>
      ) : null,
    ].filter(Boolean);

    const hasAny = intentFields.length > 0 || storyFields.length > 0 || executionFields.length > 0;
    return (
      <div className="flex min-w-0 flex-col gap-5" data-testid="book-blueprint-fields">
        {!hasAny ? (
          <BlueprintFieldGroup name="立意" hint="这本书要说什么">
            <p className="py-2 text-body text-ink-3">
              还没有写全书蓝图。可以先记下一幕戏、一句对白，或一个还没想好的结尾。
            </p>
          </BlueprintFieldGroup>
        ) : (
          <>
            {intentFields.length > 0 ? (
              <BlueprintFieldGroup name="立意" hint="这本书要说什么">
                <dl className="grid gap-3">{intentFields}</dl>
              </BlueprintFieldGroup>
            ) : null}
            {storyFields.length > 0 ? (
              <BlueprintFieldGroup name="故事" hint="发生了什么">
                <dl className="grid gap-3">{storyFields}</dl>
              </BlueprintFieldGroup>
            ) : null}
            {executionFields.length > 0 ? (
              <BlueprintFieldGroup name="执行" hint="怎么写">
                <dl className="grid gap-3">{executionFields}</dl>
              </BlueprintFieldGroup>
            ) : null}
          </>
        )}
      </div>
    );
  }

  const goalFields = [
    hasText(content.purpose) ? <Field key="purpose" label="本章目的" value={content.purpose} /> : null,
    content.goals.length ? (
      <Field key="goals" label="目标清单">
        <ul className="list-disc space-y-1 pl-5">{content.goals.map((goal) => <li key={goal.id}>{goal.text}</li>)}</ul>
      </Field>
    ) : null,
    hasText(content.conflict_and_emotion) ? (
      <Field key="conflict_and_emotion" label="冲突与情绪要求" value={content.conflict_and_emotion} />
    ) : null,
  ].filter(Boolean);

  const showContinuity = Boolean(
    content.continuity
    || continuityStatus?.state === 'predecessor_changed'
    || continuityStatus?.state === 'settlement_updated',
  );

  const howFields = [
    hasText(content.direction) ? <Field key="direction" label="走向说明" value={content.direction} /> : null,
    content.outline.length ? (
      <Field key="outline" label="本章大纲">
        <ol className="list-decimal space-y-1 pl-5">{content.outline.map((beat) => <li key={beat.id}>{beat.text}</li>)}</ol>
      </Field>
    ) : null,
    content.pov_entity_id ? (
      <Field key="pov_entity_id" label="视角人物" value={resolveActor(content.pov_entity_id)} />
    ) : null,
    content.participant_entity_ids.length ? (
      <Field
        key="participant_entity_ids"
        label="出场人物"
        value={content.participant_entity_ids.map(resolveActor).join('、')}
      />
    ) : null,
    content.mentioned_entity_ids?.length ? (
      <Field
        key="mentioned_entity_ids"
        label="仅提及人物"
        value={content.mentioned_entity_ids.map(resolveActor).join('、')}
      />
    ) : null,
    content.thread_plans.length ? (
      <Field key="thread_plans" label="故事线计划">
        <ul className="list-disc space-y-1 pl-5">
          {content.thread_plans.map((plan, index) => (
            <li key={`${plan.thread_id}-${index}`}>
              <strong>{resolveThread(plan.thread_id)}</strong>
              {plan.note ? `：${plan.note}` : ''}
            </li>
          ))}
        </ul>
      </Field>
    ) : null,
    content.scene_beats?.length ? (
      <Field key="scene_beats" label="本章场景">
        <ol className="list-decimal space-y-2 pl-5">
          {content.scene_beats.map((beat) => (
            <li key={beat.id}>
              <strong>{beat.title || beatKindLabel(beat.beat_kind)}</strong>
              {beat.title && beat.beat_kind && beat.beat_kind !== 'scene' ? (
                <span className="ml-2 text-meta text-ink-3">{beatKindLabel(beat.beat_kind)}</span>
              ) : null}
              {beat.active_entity_id ? (
                <span className="ml-2 text-meta text-ink-3">{resolveActor(beat.active_entity_id)}</span>
              ) : null}
              {beat.hook_label ? <span className="ml-2 text-meta text-orange">[{beat.hook_label}]</span> : null}
              {beat.action ? <p>{beat.action}</p> : null}
              {beat.outcome ? <p>{beat.outcome}</p> : null}
              {beat.emotion ? <p className="text-ui text-ink-2">{beat.emotion}</p> : null}
              {beat.subtext ? <div className="text-meta text-ink-2">{beat.subtext}</div> : null}
            </li>
          ))}
        </ol>
      </Field>
    ) : null,
    showContinuity ? (
      <Field key="continuity" label="跨章承接">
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
                ? ` · 承接自${predecessorHandoff.chapter_title || '上一章'}（${continuitySourceKindLabel(predecessorHandoff.source_kind)}）`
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
                  章首：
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
                  章末：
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
    ) : null,
  ].filter(Boolean);

  const noteFields = [
    hasText(content.summary) ? <Field key="summary" label="章节摘要" value={content.summary} /> : null,
    hasText(content.author_notes) ? <Field key="author_notes" label="作者备注" value={content.author_notes} /> : null,
  ].filter(Boolean);

  const hasAny = goalFields.length > 0 || howFields.length > 0 || noteFields.length > 0;
  return (
    <div className="flex min-w-0 flex-col gap-5" data-testid="chapter-blueprint-fields">
      {!hasAny ? (
        <BlueprintFieldGroup name="本章目标" hint="这一章要完成什么">
          <p className="py-2 text-body text-ink-3">
            这一章还没有规划。想让谁出场？先写下这一章会发生的事。
          </p>
        </BlueprintFieldGroup>
      ) : (
        <>
          {goalFields.length > 0 ? (
            <BlueprintFieldGroup name="本章目标" hint="这一章要完成什么">
              <dl className="grid gap-3">{goalFields}</dl>
            </BlueprintFieldGroup>
          ) : null}
          {howFields.length > 0 ? (
            <BlueprintFieldGroup name="怎么写" hint="从哪开始、怎么走">
              <dl className="grid gap-3">{howFields}</dl>
            </BlueprintFieldGroup>
          ) : null}
          {noteFields.length > 0 ? (
            <BlueprintFieldGroup name="备注" hint="给自己看的">
              <dl className="grid gap-3">{noteFields}</dl>
            </BlueprintFieldGroup>
          ) : null}
        </>
      )}
    </div>
  );
}

export function bookFieldCount(content: BlueprintContent): number | null {
  return content.kind === 'book'
    ? [content.premise, content.themes, content.synopsis, content.structure, content.style_requirements, content.author_notes].filter((value) => value.trim()).length
    : null;
}
