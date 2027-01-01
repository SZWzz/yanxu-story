import { useEffect, useState } from 'react';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { Button } from '../../components/ui/Button';
import type { CharacterVoice } from '../../services/storyTypes';
import { useChapterActions } from '../chapters/ChapterActions';
import { VOICE_FIELDS } from '../story/character-profile/characterProfileFields';
import { loadLocalVoiceArchive } from './editorDrafts';
import { fetchCharacterVoices, type CharacterVoicePage } from './services';
import { useCharacterRefresh } from './VoiceCharacters';
import type { BlueprintCharacterVoiceCard } from './types';

const PAGE_SIZE = 10;

function VoiceDetails({ voice }: { voice: CharacterVoice }) {
  return <dl className="grid gap-1 text-ui text-ink-2">
    {VOICE_FIELDS.map(({ id, label }) => {
      const value = voice[id];
      if (!value?.length) return null;
      return <div key={id} className="grid grid-cols-[4.5em_minmax(0,1fr)] gap-2">
        <dt className="text-ink-3">{label}</dt>
        <dd className="whitespace-pre-wrap [overflow-wrap:anywhere]">{Array.isArray(value) ? value.join('、') : value}</dd>
      </div>;
    })}
  </dl>;
}

/** Read-only projection. The book draft and its revision are deliberately not inputs. */
export function BookCharacterVoiceCardsSection({ projectId }: { projectId: string }) {
  const actions = useChapterActions();
  const version = useCharacterRefresh(projectId);
  const [term, setTerm] = useState('');
  const [request, setRequest] = useState({ query: '', offset: 0 });
  const [page, setPage] = useState<CharacterVoicePage | 'loading' | 'failed'>('loading');
  const [archive, setArchive] = useState<BlueprintCharacterVoiceCard[] | null>([]);
  useEffect(() => {
    let active = true;
    void loadLocalVoiceArchive(projectId).then(cards => {
      if (active) setArchive(cards);
    }).catch(() => { if (active) setArchive(null); });
    return () => { active = false; };
  }, [projectId]);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setPage('loading');
    void fetchCharacterVoices(projectId, { ...request, limit: PAGE_SIZE }, signal).then(result => {
      if (signal.aborted) return;
      if (result.kind !== 'ok') return setPage('failed');
      if (request.offset && request.offset >= result.value.total) {
        setRequest({ query: request.query, offset: 0 });
        return;
      }
      setPage(result.value);
    }).catch(() => { if (!signal.aborted) setPage('failed'); });
    return () => controller.abort();
  }, [projectId, request, version]);

  const search = () => setRequest({ query: term.trim(), offset: 0 });
  const move = (delta: number) => setRequest({ ...request, offset: request.offset + delta });
  return <section aria-label="角色声音总览" className="grid min-w-0 gap-3 py-3">
    <p className="text-meta text-ink-3">在「人物资料 → 说话方式」编辑或请助手拟声音卡。这里仅显示已保存的内容。</p>
    <div className="flex items-end gap-2">
      <ProjectTextField label="检索角色" className="min-w-0 flex-1" placeholder="按姓名搜索" maxLength={200}
        value={term} onChange={setTerm} onKeyDown={event => {
          if (event.key !== 'Enter' || event.nativeEvent.isComposing) return;
          event.preventDefault();
          search();
        }} />
      <Button size="sm" variant="secondary" onClick={search}>搜索角色</Button>
    </div>
    {page === 'loading' ? <p role="status" className="text-meta text-ink-3">正在读取人物资料…</p>
      : page === 'failed' ? <p role="alert" className="text-meta text-orange">暂时无法读取人物声音。
        <Button size="xs" variant="quiet" onClick={() => setRequest({ ...request })}>重试</Button></p>
      : !page.total ? <p role="status" className="text-meta text-ink-2">
        {request.query ? '没有匹配的角色声音。' : '还没有设置角色声音。'}
      </p> : <>
        <ul className="grid min-w-0 gap-3">
          {page.items.map(row => <li key={row.entity_id} className="grid min-w-0 gap-2 border-t border-line-soft pt-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="min-w-0 font-medium text-ink [overflow-wrap:anywhere]">{row.name}
                <span className="ml-2 text-meta font-normal text-ink-3">{row.entity_id}</span>
              </h4>
              {actions?.projectId === projectId && <Button size="sm" variant="quiet"
                aria-label={'查看' + row.name + '的人物资料 · ' + row.entity_id}
                onClick={() => actions.open({ kind: 'story-entity', entityId: row.entity_id })}>查看人物资料</Button>}
            </div>
            <VoiceDetails voice={row}/>
          </li>)}
        </ul>
        <div className="flex flex-wrap items-center justify-between gap-2 text-meta text-ink-3">
          <span>{request.offset + 1}–{request.offset + page.items.length} / {page.total} 位角色</span>
          {page.total > PAGE_SIZE && <div className="flex gap-2">
            <Button size="sm" variant="quiet" disabled={!request.offset} onClick={() => move(-PAGE_SIZE)}>上一页</Button>
            <Button size="sm" variant="quiet" disabled={request.offset + PAGE_SIZE >= page.total}
              onClick={() => move(PAGE_SIZE)}>下一页</Button>
          </div>}
        </div>
      </>}
    {archive === null ? <p role="alert" className="text-meta text-orange">旧版本机草稿暂时无法读取。</p> :
      archive.length > 0 && <details className="text-ui text-ink-2">
        <summary>旧版本机草稿中的声音卡（未采用）</summary>
        <p className="my-2 text-meta text-ink-3">这些内容仅供核对。需要保留的部分请另存到对应人物资料。</p>
        {archive.map(card => <div key={card.entity_id} className="my-2">
          <span className="text-meta">{card.entity_id}</span>
          <VoiceDetails voice={card} />
        </div>)}
      </details>}
  </section>;
}
