import type { BookBlueprintContent } from './types';
import { BookCharacterVoiceCardsSection } from './BookCharacterVoiceCardsSection';
import { BookStyleAndIsolationSection } from './BookStyleAndIsolationSection';
import { ProjectTextAreaField } from '../../components/forms/ProjectTextAreaField';

// A scene and a loose outline are enough to begin. The other planning fields
// stay available without becoming a checklist for opening a book.
export function BookBlueprintFields({
  projectId,
  content,
  actors = [],
  hideStructure = false,
  disabled,
  onChange,
}: {
  projectId?: string;
  content: BookBlueprintContent;
  actors?: ReadonlyArray<{ id: string; name: string }>;
  disabled?: boolean;
  hideStructure?: boolean;
  onChange: (next: BookBlueprintContent) => void;
}) {
  const tools = [
    ['禁用词', content.style_profile?.custom_banned_phrases?.length],
    ['隔离词', content.reference_isolation?.forbidden_proper_nouns?.length],
    ['样稿', content.style_profile?.voice_exemplars?.length],
    ['对照', content.style_profile?.contrast_pairs?.length],
  ].filter(([, count]) => count).map(([label, count]) => label + ' ' + count).join(' · ');
  const textField = (key: 'premise' | 'structure' | 'themes' | 'synopsis' | 'style_requirements' | 'author_notes',
    label: string, rows: number, placeholder?: string) => (
    <ProjectTextAreaField label={label} value={content[key]} rows={rows} disabled={disabled}
      placeholder={placeholder} description={key === 'structure' ? '与全书大纲共用同一份文字。' : undefined}
      className="text-ui font-medium text-ink-2"
      textareaClassName="mt-1 min-h-12 w-full resize-y rounded-control border border-line bg-surface px-3 py-2 text-body font-normal leading-7 text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
      onChange={value => onChange({ ...content, [key]: value })} />
  );
  return (
    <div className="grid min-w-0 gap-3" data-testid="book-blueprint-editor">
      <div id="book-core-fields" className="grid gap-4">
        {textField('premise', '创作前提', 4, '是哪一个画面、人物或念头，让你想写这个故事？')}
        {!hideStructure && textField('structure', '整体结构', 5, '故事会往哪里走？可以只写你想好的部分。')}
      </div>
      <details className="blueprint-fold">
        <summary>梗概、主题与备注</summary>
        <div className="grid gap-3 py-3">
          {textField('synopsis', '故事梗概', 5)}
          {textField('themes', '主题', 2)}
          {textField('author_notes', '作者备注', 3)}
        </div>
      </details>
      <details data-testid="book-voice-cards-disclosure" className="blueprint-fold">
        <summary>角色声音卡{content.character_voice_cards?.length ? (
          <span className="ml-2 text-meta text-ink-3">已配 {content.character_voice_cards.length} 张</span>
        ) : null}</summary>
        <BookCharacterVoiceCardsSection
          projectId={projectId}
          content={content}
          actors={actors}
          disabled={disabled}
          onChange={onChange}
        />
      </details>
      <details data-testid="book-style-isolation-disclosure" className="blueprint-fold">
        <summary>文风与参考作品{tools && <span className="ml-2 text-meta text-ink-3">{tools}</span>}</summary>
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
