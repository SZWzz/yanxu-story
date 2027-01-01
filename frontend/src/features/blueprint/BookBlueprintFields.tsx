import { useState } from 'react';
import type { BookBlueprintContent } from './types';
import { BookSettingsPanel, type BookSettingsActions } from './BookSettingsPanel';
import { BookCharacterVoiceCardsSection } from './BookCharacterVoiceCardsSection';
import { BookStyleAndIsolationSection } from './BookStyleAndIsolationSection';
import { ProjectTextAreaField } from '../../components/forms/ProjectTextAreaField';

// A scene and a loose outline are enough to begin. The other planning fields
// stay available without becoming a checklist for opening a book.
export function BookBlueprintFields({
  projectId,
  content,
  hideStructure = false,
  disabled,
  actions,
  visible = true,
  onChange,
}: {
  projectId?: string;
  content: BookBlueprintContent;
  disabled?: boolean;
  actions?: BookSettingsActions;
  visible?: boolean;
  hideStructure?: boolean;
  onChange: (next: BookBlueprintContent) => void;
}) {
  const [voicesOpen, setVoicesOpen] = useState(false);
  const baseline = actions?.current.content.kind === 'book' ? actions.current.content : null;
  const status = (keys: (keyof BookBlueprintContent)[], present: boolean) => {
    if (!baseline) return null;
    const changed = keys.some(key => JSON.stringify(content[key]) !== JSON.stringify(baseline[key]));
    const note = changed ? '有本地修改' : present ? '已有内容' : '';
    return note && <span className="ml-2 text-meta font-normal text-ink-3">{note}</span>;
  };
  const tools = [
    ['禁用词', content.style_profile?.custom_banned_phrases?.length],
    ['隔离词', content.reference_isolation?.forbidden_proper_nouns?.length],
    ['样稿', content.style_profile?.voice_exemplars?.length],
    ['对照', content.style_profile?.contrast_pairs?.length],
  ].filter(([, count]) => count).map(([label, count]) => label + ' ' + count).join(' · ');
  const textField = (key: 'premise' | 'structure' | 'themes' | 'synopsis' | 'style_requirements' | 'author_notes',
    label: string, rows: number, placeholder?: string) => (
    <div data-book-source={label}><ProjectTextAreaField label={label} value={content[key]} rows={rows} disabled={disabled}
      placeholder={placeholder} description={key === 'structure' ? '与全书大纲共用同一份文字。' : undefined}
      className="text-ui font-medium text-ink-2"
      textareaClassName="mt-1 min-h-12 w-full resize-y rounded-control border border-line bg-surface px-3 py-2 text-body font-normal leading-7 text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
      onChange={value => onChange({ ...content, [key]: value })} /></div>
  );
  return (
    <div className="grid min-w-0 gap-3" data-testid="book-blueprint-editor">
      {actions && <BookSettingsPanel
        key={JSON.stringify([projectId, actions.session, actions.current.content_hash, actions.current.adopted_revision_id])}
        actions={actions} content={content} disabled={disabled || actions.disabled}/>}
      <div id="book-core-fields" className="grid gap-4">
        {textField('premise', '创作前提', 4, '是哪一个画面、人物或念头，让你想写这个故事？')}
        {!hideStructure && textField('structure', '整体结构', 5, '故事会往哪里走？可以只写你想好的部分。')}
      </div>
      <details className="blueprint-fold">
        <summary>梗概、主题与备注{status(['synopsis', 'themes', 'author_notes'],
          !!(content.synopsis || content.themes || content.author_notes))}</summary>
        <div className="grid gap-3 py-3">
          {textField('synopsis', '故事梗概', 5)}
          {textField('themes', '主题', 2)}
          {textField('author_notes', '作者备注', 3)}
        </div>
      </details>
      <details data-testid="book-voice-cards-disclosure" className="blueprint-fold"
        onToggle={event => setVoicesOpen(event.currentTarget.open)}>
        <summary>角色声音总览</summary>
        {voicesOpen && visible && projectId &&
          <BookCharacterVoiceCardsSection key={projectId} projectId={projectId} />}
      </details>
      <details data-testid="book-style-isolation-disclosure" className="blueprint-fold">
        <summary>文风与参考作品{tools && <span className="ml-2 text-meta text-ink-3">{tools}</span>}
          {status(['style_requirements', 'style_profile', 'reference_isolation'], !!(content.style_requirements || content.reference_isolation?.template_name))}
        </summary>
        <div className="grid gap-3 py-3">
          {textField('style_requirements', '风格要求', 3)}
          <BookStyleAndIsolationSection
            projectId={projectId}
            content={content}
            disabled={disabled}
            onChange={onChange}
          />
        </div>
      </details>
    </div>
  );
}
