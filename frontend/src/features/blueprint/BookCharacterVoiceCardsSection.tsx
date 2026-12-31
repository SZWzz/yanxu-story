import { useEffect, useMemo, useState, type KeyboardEvent } from 'react';

import { Button } from '../../components/ui/Button';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { fetchEntities, fetchEntity } from '../../services/story';
import type { BlueprintCharacterVoiceCard, BookBlueprintContent } from './types';

export const CHARACTER_VOICE_CARDS_MAX = 12;
export const CHARACTER_VOICE_TRAITS_MAX = 200;
export const CHARACTER_VOICE_PHRASES_MAX = 6;
export const CHARACTER_VOICE_PHRASE_LEN_MAX = 80;

function resolveActorName(id: string, nameMap: ReadonlyMap<string, string>): string {
  const known = nameMap.get(id);
  if (known) return known;
  return /^ent_/.test(id) ? '未命名人物' : id;
}

function normalizedVoiceCards(content: BookBlueprintContent): BlueprintCharacterVoiceCard[] {
  if (!Array.isArray(content.character_voice_cards)) return [];
  return content.character_voice_cards.map((card) => ({
    entity_id: card.entity_id,
    speech_traits: typeof card.speech_traits === 'string' ? card.speech_traits : '',
    catchphrases: Array.isArray(card.catchphrases) ? card.catchphrases : [],
    taboo_phrases: Array.isArray(card.taboo_phrases) ? card.taboo_phrases : [],
  }));
}

interface PhraseListEditorProps {
  label: string;
  placeholder: string;
  phrases: string[];
  draft: string;
  removeLabelPrefix: string;
  disabled?: boolean;
  onDraftChange: (value: string) => void;
  onAdd: () => void;
  onRemove: (phrase: string) => void;
}

function PhraseListEditor({
  label,
  placeholder,
  phrases,
  draft,
  removeLabelPrefix,
  disabled,
  onDraftChange,
  onAdd,
  onRemove,
}: PhraseListEditorProps) {
  const atLimit = phrases.length >= CHARACTER_VOICE_PHRASES_MAX;

  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key !== 'Enter' || event.nativeEvent.isComposing) return;
    event.preventDefault();
    if (!disabled && !atLimit && draft.trim()) {
      onAdd();
    }
  };

  return (
    <div className="grid gap-2">
      <div className="flex items-center justify-between gap-2">
        <span className="text-meta font-medium text-ink-2">{label}</span>
        <span className="font-mono numeric text-meta text-ink-3">
          {phrases.length} / {CHARACTER_VOICE_PHRASES_MAX}
        </span>
      </div>
      <div className="flex items-center gap-2">
        <input
          type="text"
          aria-label={label}
          value={draft}
          maxLength={CHARACTER_VOICE_PHRASE_LEN_MAX}
          disabled={disabled || atLimit}
          placeholder={placeholder}
          onChange={(event) => onDraftChange(event.target.value.slice(0, CHARACTER_VOICE_PHRASE_LEN_MAX))}
          onKeyDown={handleKeyDown}
          className="min-h-9 min-w-0 flex-1 rounded-control border border-line-strong bg-surface px-3 py-1 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
        />
        <Button
          size="sm"
          variant="secondary"
          disabled={disabled || atLimit || !draft.trim()}
          onClick={onAdd}
        >
          添加
        </Button>
      </div>
      {phrases.length > 0 ? (
        <ul className="flex flex-wrap gap-1" aria-label={`${label}列表`}>
          {phrases.map((phrase) => (
            <li key={phrase}>
              <Button
                size="xs"
                variant="quiet"
                disabled={disabled}
                aria-label={`${removeLabelPrefix} ${phrase}`}
                className="rounded-chip border border-line bg-inset text-ink-2"
                onClick={() => onRemove(phrase)}
              >
                {phrase} ×
              </Button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

/**
 * 角色声音卡编辑器。
 *
 * 与全书蓝图受控字段保持一致：卡片数组由父层持有；本组件仅维护搜索词、选中项与
 * 未提交短语草稿等瞬时 UI 状态。
 */
export function BookCharacterVoiceCardsSection({
  projectId,
  content,
  actors = [],
  disabled,
  onChange,
}: {
  projectId?: string;
  content: BookBlueprintContent;
  actors?: ReadonlyArray<{ id: string; name: string }>;
  disabled?: boolean;
  onChange: (next: BookBlueprintContent) => void;
}) {
  const cards = useMemo(() => normalizedVoiceCards(content), [content]);
  const [selectedEntityId, setSelectedEntityId] = useState('');
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState<Array<{ id: string; name: string }> | null>(null);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [resolvedActors, setResolvedActors] = useState<Record<string, string>>({});
  const [catchphraseDrafts, setCatchphraseDrafts] = useState<Record<string, string>>({});
  const [tabooDrafts, setTabooDrafts] = useState<Record<string, string>>({});

  const usedIds = useMemo(() => new Set(cards.map((card) => card.entity_id)), [cards]);
  const atCardLimit = cards.length >= CHARACTER_VOICE_CARDS_MAX;

  const actorNameMap = useMemo(() => {
    const map = new Map<string, string>();
    for (const actor of actors) map.set(actor.id, actor.name);
    for (const actor of searchResults ?? []) map.set(actor.id, actor.name);
    for (const [id, name] of Object.entries(resolvedActors)) map.set(id, name);
    return map;
  }, [actors, searchResults, resolvedActors]);

  const missingActorIdsKey = useMemo(
    () =>
      cards
        .map((card) => card.entity_id)
        .filter((id) => !actorNameMap.has(id))
        .sort()
        .join(','),
    [cards, actorNameMap],
  );

  useEffect(() => {
    if (!projectId || !missingActorIdsKey || typeof fetchEntity !== 'function') return;
    let active = true;
    const ids = missingActorIdsKey.split(',').filter(Boolean);
    void Promise.all(
      ids.map(async (id) => {
        const res = await fetchEntity(projectId, id);
        return res.kind === 'ok' ? ([id, res.entity.name] as const) : null;
      }),
    )
      .then((pairs) => {
        if (!active) return;
        const patch: Record<string, string> = {};
        for (const pair of pairs) {
          if (pair) patch[pair[0]] = pair[1];
        }
        if (Object.keys(patch).length > 0) {
          setResolvedActors((prev) => ({ ...prev, ...patch }));
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [projectId, missingActorIdsKey]);

  const availableActors = useMemo(() => {
    const source = searchResults ?? actors;
    const seen = new Set<string>();
    const list: Array<{ id: string; name: string }> = [];
    for (const actor of source) {
      if (usedIds.has(actor.id) || seen.has(actor.id)) continue;
      seen.add(actor.id);
      list.push(actor);
    }
    return list;
  }, [actors, searchResults, usedIds]);

  const commitCards = (nextCards: BlueprintCharacterVoiceCard[]) => {
    onChange({
      ...content,
      character_voice_cards: nextCards,
    });
  };

  const runSearch = async () => {
    if (!projectId || typeof fetchEntities !== 'function' || searching) return;
    setSearching(true);
    setSearchError(null);
    const res = await fetchEntities(projectId, {
      kind: 'character',
      q: searchQuery.trim() || undefined,
      limit: 60,
    }).catch(() => ({ kind: 'failed' as const, detail: '搜索失败' }));
    setSearching(false);
    if (res.kind !== 'ok') {
      setSearchError('角色检索失败，请稍后重试。');
      return;
    }
    const items = res.entities.map((row) => ({ id: row.id, name: row.name }));
    setSearchResults(items);
    const firstAvailable = items.find((item) => !usedIds.has(item.id));
    setSelectedEntityId(firstAvailable ? firstAvailable.id : '');
  };

  const addCard = () => {
    const targetId = selectedEntityId.trim();
    if (!targetId || usedIds.has(targetId) || atCardLimit) return;
    commitCards([
      ...cards,
      {
        entity_id: targetId,
        speech_traits: '',
        catchphrases: [],
        taboo_phrases: [],
      },
    ]);
    setSelectedEntityId('');
  };

  const removeCard = (entityId: string) => {
    commitCards(cards.filter((card) => card.entity_id !== entityId));
    setCatchphraseDrafts((prev) => {
      const next = { ...prev };
      delete next[entityId];
      return next;
    });
    setTabooDrafts((prev) => {
      const next = { ...prev };
      delete next[entityId];
      return next;
    });
  };

  const updateCard = (
    entityId: string,
    updater: (card: BlueprintCharacterVoiceCard) => BlueprintCharacterVoiceCard,
  ) => {
    commitCards(cards.map((card) => (card.entity_id === entityId ? updater(card) : card)));
  };

  const addPhrase = (entityId: string, field: 'catchphrases' | 'taboo_phrases') => {
    const draftMap = field === 'catchphrases' ? catchphraseDrafts : tabooDrafts;
    const setDraftMap = field === 'catchphrases' ? setCatchphraseDrafts : setTabooDrafts;
    const clean = (draftMap[entityId] ?? '').trim().slice(0, CHARACTER_VOICE_PHRASE_LEN_MAX);
    if (!clean) return;
    updateCard(entityId, (card) => {
      const list = card[field];
      if (list.length >= CHARACTER_VOICE_PHRASES_MAX || list.includes(clean)) return card;
      return { ...card, [field]: [...list, clean] };
    });
    setDraftMap((prev) => ({ ...prev, [entityId]: '' }));
  };

  const removePhrase = (entityId: string, field: 'catchphrases' | 'taboo_phrases', phrase: string) => {
    updateCard(entityId, (card) => ({
      ...card,
      [field]: card[field].filter((item) => item !== phrase),
    }));
  };

  const effectiveSelectedId =
    selectedEntityId && availableActors.some((actor) => actor.id === selectedEntityId)
      ? selectedEntityId
      : '';

  return (
    <section
      className="grid gap-3 rounded-card border border-line bg-inset p-4"
      aria-label="角色声音卡"
      data-testid="character-voice-cards-panel"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div className="grid gap-1">
          <div className="flex items-center gap-2">
            <h4 className="text-ui font-semibold text-ink">角色声音卡</h4>
            <span className="rounded-chip bg-surface px-2 py-0.5 font-mono numeric text-meta text-ink-3">
              {cards.length} / {CHARACTER_VOICE_CARDS_MAX}
            </span>
          </div>
          <p className="text-meta text-ink-3">
            记下人物的说话习惯、口头禅和不会说的词。助手只在人物出场时参考这些提示。
          </p>
        </div>
      </div>

      <div className="grid gap-2">
        {projectId ? (
          <div className="flex items-end gap-2">
            <ProjectTextField
              label="检索角色"
              ariaLabel="检索角色"
              className="min-w-0 flex-1"
              value={searchQuery}
              disabled={disabled || searching || atCardLimit}
              placeholder="按姓名搜索角色（支持超过 60 位角色的项目）"
              onChange={setSearchQuery}
              onKeyDown={(event) => {
                if (event.key !== 'Enter' || event.nativeEvent.isComposing) return;
                event.preventDefault();
                void runSearch();
              }}
            />
            <Button
              size="sm"
              variant="secondary"
              disabled={disabled || searching || atCardLimit}
              onClick={() => { void runSearch(); }}
            >
              {searching ? '搜索中…' : '搜索角色'}
            </Button>
          </div>
        ) : null}
        {searchError ? (
          <p className="text-meta text-red" role="status">{searchError}</p>
        ) : null}
        <div className="flex flex-wrap items-end gap-2">
          <label className="grid min-w-0 flex-1 gap-1 text-meta text-ink-2">
            <span>选择角色</span>
            <select
              aria-label="选择角色"
              value={effectiveSelectedId}
              disabled={disabled || atCardLimit || availableActors.length === 0}
              onChange={(event) => setSelectedEntityId(event.target.value)}
              className="min-h-9 w-full min-w-0 rounded-control border border-line-strong bg-surface px-3 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
            >
              <option value="">
                {atCardLimit
                  ? `已达 ${CHARACTER_VOICE_CARDS_MAX} 张上限`
                  : availableActors.length === 0
                    ? searchResults !== null
                      ? '未找到可添加的匹配角色'
                      : '暂无可添加的角色'
                    : '请选择要添加声音卡的角色…'}
              </option>
              {availableActors.map((actor) => (
                <option key={actor.id} value={actor.id}>
                  {actor.name}
                </option>
              ))}
            </select>
          </label>
          <Button
            size="sm"
            variant="secondary"
            disabled={disabled || atCardLimit || !effectiveSelectedId}
            onClick={addCard}
          >
            添加声音卡
          </Button>
        </div>
      </div>

      {cards.length === 0 ? (
        <p className="rounded-control border border-line-soft bg-surface px-3 py-2 text-meta text-ink-3">
          尚未添加角色声音卡。从上方选择关键角色，即可记下其说话习惯、口头禅与禁用表达。
        </p>
      ) : (
        <ul className="grid gap-3" aria-label="已添加的角色声音卡">
          {cards.map((card) => {
            const name = resolveActorName(card.entity_id, actorNameMap);
            return (
              <li
                key={card.entity_id}
                aria-label={`${name}的声音卡`}
                className="grid gap-3 rounded-card border border-line bg-surface p-3"
              >
                <div className="flex items-center justify-between gap-2 border-b border-line-soft pb-2">
                  <span className="text-ui font-semibold text-ink">{name}</span>
                  <Button
                    size="xs"
                    variant="quiet"
                    disabled={disabled}
                    className="text-red"
                    onClick={() => removeCard(card.entity_id)}
                  >
                    移除声音卡
                  </Button>
                </div>

                <label className="grid gap-1">
                  <span className="flex items-center justify-between gap-2">
                    <span className="text-meta font-medium text-ink-2">说话特征</span>
                    <span className="font-mono numeric text-meta text-ink-3">
                      {card.speech_traits.length} / {CHARACTER_VOICE_TRAITS_MAX}
                    </span>
                  </span>
                  <textarea
                    aria-label="说话特征"
                    rows={2}
                    maxLength={CHARACTER_VOICE_TRAITS_MAX}
                    value={card.speech_traits}
                    disabled={disabled}
                    placeholder="例如：惜字如金、爱反问、情绪越重语速越慢"
                    onChange={(event) => {
                      const nextTraits = event.target.value.slice(0, CHARACTER_VOICE_TRAITS_MAX);
                      updateCard(card.entity_id, (current) => ({ ...current, speech_traits: nextTraits }));
                    }}
                    className="min-h-11 w-full resize-y rounded-control border border-line-strong bg-surface px-3 py-1.5 text-ui leading-6 text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
                  />
                </label>

                <PhraseListEditor
                  label="常用口头禅（最多 6 项）"
                  placeholder="例如：慢着 / 我算过了"
                  phrases={card.catchphrases}
                  draft={catchphraseDrafts[card.entity_id] ?? ''}
                  removeLabelPrefix="移除口头禅"
                  disabled={disabled}
                  onDraftChange={(value) =>
                    setCatchphraseDrafts((prev) => ({ ...prev, [card.entity_id]: value }))
                  }
                  onAdd={() => addPhrase(card.entity_id, 'catchphrases')}
                  onRemove={(phrase) => removePhrase(card.entity_id, 'catchphrases', phrase)}
                />

                <PhraseListEditor
                  label="禁用表达（最多 6 项）"
                  placeholder="例如：网络热词 / 冗长感叹句"
                  phrases={card.taboo_phrases}
                  draft={tabooDrafts[card.entity_id] ?? ''}
                  removeLabelPrefix="移除禁用表达"
                  disabled={disabled}
                  onDraftChange={(value) =>
                    setTabooDrafts((prev) => ({ ...prev, [card.entity_id]: value }))
                  }
                  onAdd={() => addPhrase(card.entity_id, 'taboo_phrases')}
                  onRemove={(phrase) => removePhrase(card.entity_id, 'taboo_phrases', phrase)}
                />
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
