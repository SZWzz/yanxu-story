/** Display-only labels: never rewrite a provider capability value. */
const REASONING_LABELS: Record<string, string> = {
  none: '关闭', disabled: '关闭', enabled: '开启', auto: '自动',
  minimal: '极低', low: '低', medium: '中', high: '高', xhigh: '极高', max: '最高', ultra: '超高',
};

export function reasoningOptionLabel(option: { value: string; label?: string }): string {
  const label = option.label?.trim();
  if (label && label.toLowerCase() !== option.value.toLowerCase()) return label;
  return REASONING_LABELS[option.value] ?? label ?? option.value;
}
