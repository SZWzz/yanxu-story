export interface TermProfileDraft {
  aliases: string;
  domain: string;
  usage_note: string;
}

export const TERM_PROFILE_TEXT_FIELDS = [
  { id: 'domain', label: '所属领域', maxLength: 2000, placeholder: '例如修炼体系、地域称谓或宗教仪式' },
  { id: 'usage_note', label: '用法说明 / 易混淆概念', maxLength: 2000, placeholder: '说明用法、禁忌，或与相近概念的区别' },
] as const;

export function termAliasesToDraft(aliases: readonly string[] | undefined): string {
  return (aliases ?? []).join('\n');
}

export function termAliasesFromDraft(value: string): string[] {
  return value.split(/\r?\n/).map((alias) => alias.trim()).filter(Boolean);
}

export function termAliasValidationError(aliases: readonly string[]): string | null {
  if (aliases.length > 50) return '术语别名最多填写 50 条。';
  if (aliases.some((alias) => Array.from(alias).length > 160)) return '每条术语别名最多 160 个字符。';
  return null;
}
