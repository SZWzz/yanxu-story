import { useWritingPreferences } from '../../state/writingPreferences';

export function ReadingPreferences() {
  const preferences = useWritingPreferences(state => state.preferences);
  const update = useWritingPreferences(state => state.update);
  return <details className="min-w-0 px-2 py-2">
    <summary role="button" className="cursor-pointer rounded-control text-ui font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">阅读偏好</summary>
    <fieldset className="mt-3 flex min-w-0 flex-col gap-2">
    <legend className="sr-only">阅读偏好</legend>
    {([
      ['fontSize', '字号', [[16, '标准 · 16'], [18, '较大 · 18'], [20, '大号 · 20']]],
      ['lineHeight', '行距', [[1.7, '紧凑'], [1.9, '舒展'], [2.2, '宽松']]],
      ['width', '正文宽度', [[640, '窄'], [768, '标准'], [896, '宽']]],
    ] as const).map(([key, label, options]) => <label key={key} className="flex items-center justify-between gap-2 text-ui text-ink-2">
      <span className="w-16 shrink-0">{label}</span>
      <select aria-label={label} value={preferences[key]} onChange={event => update({ [key]: Number(event.target.value) })} className="h-11 min-w-0 flex-1 rounded-control border border-line bg-field px-2 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent sm:h-8">
        {options.map(([value, text]) => <option key={value} value={value}>{text}</option>)}
      </select>
    </label>)}
    <label className="flex items-center justify-between gap-2 text-ui text-ink-2">
      <span className="w-16 shrink-0">段间距</span>
      <select
        aria-label="段间距"
        value={preferences.paragraphGap}
        onChange={event => update({ paragraphGap: event.target.value === 'small' ? 'small' : event.target.value === 'large' ? 'large' : 'none' })}
        className="h-11 min-w-0 flex-1 rounded-control border border-line bg-field px-2 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent sm:h-8"
      >
        <option value="none">按行高</option>
        <option value="small">略松</option>
        <option value="large">明显分段</option>
      </select>
    </label>
    {([
      ['indentFirstLine', '首行缩进', '每个正文段落缩进两字（标题、列表、引用不缩）'],
      ['typewriter', '打字机模式', '光标所在行保持在屏幕中部，不用追着底部写'],
      ['focusParagraph', '聚焦段落', '只留光标所在行，其他段落淡化'],
      ['showFormatToolbar', '格式工具栏', '在正文上方显示加粗、斜体、标题、引用与列表按钮（专注模式自动隐藏）'],
      ['spellcheck', '浏览器拼写检查', '关闭可避免中文奇幻专有名词满屏红线'],
    ] as const).map(([key, label, hint]) => (
      <label key={key} className="flex items-start justify-between gap-2 text-ui text-ink-2" title={hint}>
        <span className="min-w-0 flex-1 pt-1">{label}</span>
        <input
          type="checkbox"
          aria-label={label}
          checked={preferences[key]}
          onChange={event => update({ [key]: event.target.checked })}
          className="mt-1 size-4 shrink-0 accent-accent"
        />
      </label>
    ))}
  </fieldset>
  </details>;
}
