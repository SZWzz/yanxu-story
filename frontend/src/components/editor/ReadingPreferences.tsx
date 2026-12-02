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
  </fieldset>
  </details>;
}
