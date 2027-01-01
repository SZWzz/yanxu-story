import { useEffect, useState } from 'react';
import { Button } from '../../components/ui/Button';
import { BOOK_SECTION_LABELS, type OpenBookTask } from '../agent/chapterTask';
import { withMaterial } from './BlueprintAgentActions';
import { bookSettingsTask } from './bookSettingsTask';
import type { BlueprintCurrent, BookBlueprintContent } from './types';

type Section = keyof typeof BOOK_SECTION_LABELS;
const order = Object.keys(BOOK_SECTION_LABELS) as Section[];
const textFields = {
  premise: '创作前提', synopsis: '故事梗概', themes: '主题', author_notes: '作者备注',
  structure: '整体结构', style_requirements: '风格要求',
} as const;

type BookQuote = { label: string; text: string };
export type SuggestionStatus = { id?: string; reviewed?: boolean; failed?: boolean };
export interface BookSettingsActions {
  open: OpenBookTask;
  current: BlueprintCurrent;
  session?: string | null;
  disabled?: boolean;
  manual: boolean;
  pending?: SuggestionStatus;
  review: (id: string) => void;
  quote?: BookQuote;
  clearQuote: () => void;
}

function settingsExcerpts(book: BookBlueprintContent, baseline: BookBlueprintContent, quote?: BookQuote) {
  const fields = Object.keys(textFields) as (keyof typeof textFields)[];
  if (quote) {
    const key = fields.find(field => textFields[field] === quote.label);
    if (!key || !book[key]?.replace(/\r\n/g, '\n').includes(quote.text)) return [];
    const adopted = baseline[key] === book[key];
    return [{ label: quote.label + (adopted ? ' · 已采用选段' : ' · 未采用选段'), text: quote.text }];
  }
  return fields.filter(key => book[key]?.trim() && book[key] !== baseline[key])
    .map(key => ({label: textFields[key] + ' · 未采用', text: book[key]}));
}

function toggle<T>(values: T[], item: T) {
  return values.includes(item) ? values.filter(value => value !== item) : [...values, item];
}

export function BookSettingsPanel({ actions, content, disabled }: {
  actions: BookSettingsActions; content: BookBlueprintContent; disabled?: boolean;
}) {
  const { current, open, manual, pending, quote } = actions;
  const [picked, setPicked] = useState<Section[]>([]);
  const [included, setIncluded] = useState<string[]>([]);
  const [alternate, setAlternate] = useState<string>();
  useEffect(() => { setIncluded([]); }, [content, quote]);
  if (current.content.kind !== 'book') return null;

  const sections = order.filter(key => picked.includes(key));
  const excerpts = settingsExcerpts(content, current.content, quote);
  const excerpt = excerpts.filter(item => included.includes(item.label)).map(item => '【' + item.label + '】\n' + item.text).join('\n');
  const discussion = withMaterial('请和我讨论全书设定中的' + sections.map(key => BOOK_SECTION_LABELS[key]).join('、')
    + '。只讨论，不保存提案、资料或正文。', excerpt);
  const proposal = bookSettingsTask({
    sections, character_ids: [], base_revision_id: current.adopted_revision_id,
  }, excerpt);
  const stale = !((current.alignment === 'adopted' && !!current.adopted_revision_id)
    || (current.alignment === 'empty' && current.adopted_revision_id === null))
    || current.target_ref.scope_key !== 'book' || current.target_ref.current_content_hash !== current.content_hash
    || current.target_ref.adopted_revision_id !== current.adopted_revision_id;
  const canPropose = current.book_settings_available === true && !stale;
  const needsChoice = manual || !!pending?.id;
  const choice = JSON.stringify([current.adopted_revision_id, pending?.id, manual]);
  const unready = !sections.length || disabled;
  const blocked = unready || !pending || pending.failed || (pending.id && !pending.reviewed)
    || (needsChoice && alternate !== choice);
  return <fieldset aria-label="选择全书设定" disabled={disabled}
    className="grid min-w-0 gap-3 rounded-control border border-line-soft bg-inset p-3 text-ui text-ink-2">
    <legend className="px-1 font-medium">选择全书设定</legend>
    <div className="grid grid-cols-2 gap-2 @xl:grid-cols-4">
      {order.map(key => <label key={key} className="flex min-h-7 items-center gap-2">
        <input type="checkbox" checked={picked.includes(key)}
          onChange={() => setPicked(toggle(picked, key))}/>{BOOK_SECTION_LABELS[key]}
      </label>)}
    </div>
    {!!excerpts.length && <fieldset className="grid min-w-0 gap-2">
      <legend className="mb-1 text-meta">带入本地选段</legend>
      {excerpts.map(item => <label key={item.label} className="grid gap-1">
        <span className="flex items-center gap-2"><input type="checkbox" aria-label={item.label}
          checked={included.includes(item.label)} onChange={() => setIncluded(toggle(included, item.label))}/>{item.label}</span>
        <span className="max-h-28 overflow-auto whitespace-pre-wrap rounded-control bg-surface p-2 text-meta [overflow-wrap:anywhere]">{item.text}</span>
      </label>)}
      {quote && <Button variant="quiet" size="xs" className="justify-self-start" onClick={actions.clearQuote}>取消选段</Button>}
    </fieldset>}
    <div className="grid gap-1 text-meta">
      {stale ? <p className="text-orange">请先核对当前全书版本，再拟设定。</p> : canPropose && <>
        {!pending && <p role="status">正在核对待审稿…</p>}
        {pending?.failed && <p role="alert">暂时无法核对待审稿，请重新读取建议。</p>}
        {pending?.id && <Button className="justify-self-start" size="sm" variant="secondary"
          onClick={() => actions.review(pending.id!)}>先审阅待审稿</Button>}
        {needsChoice ? <label className="flex items-center gap-2">
          <input type="checkbox" checked={alternate === choice} disabled={!!pending?.id && !pending.reviewed}
            onChange={event => setAlternate(event.target.checked ? choice : undefined)}/>
          {current.adopted_revision_id ? '以已采用版为基础另拟' : '从空白蓝图另拟'}
        </label> : <p>{current.adopted_revision_id ? '以已采用版为基础，只拟选中的设定。' : '从空白蓝图开始，只拟选中的设定。'}</p>}
      </>}
      <p>保留原稿。只把勾选的素材带入对话，由你确认后发送。</p>
      {(discussion.length > 20_000 || proposal.text.length > 20_000) &&
        <p role="alert" className="text-orange">预填内容超过 20,000 字，请缩短选段。</p>}
    </div>
    <div className="flex flex-wrap gap-2">
      <Button variant="secondary" size="sm" disabled={unready || discussion.length > 20_000}
        onClick={() => open({ title: '讨论全书设定', text: discussion, readOnly: true, replaceOnly: true })}>和助手讨论</Button>
      {canPropose && <Button variant="accent" size="sm" disabled={!!blocked || proposal.text.length > 20_000}
        onClick={() => open(proposal)}>只拟这几项</Button>}
    </div>
  </fieldset>;
}
