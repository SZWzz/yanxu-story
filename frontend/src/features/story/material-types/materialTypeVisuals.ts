import { Book, Building, Cube, Flash, Globe, MapPin, Shield, Star, User } from 'iconoir-react';

/**
 * 资料类型的图标与颜色（AM15 收尾）。
 *
 * 白名单，两边都不猜：只有这张表里的值会被画出来，未知值一律不显示（宁可没有图标，
 * 也不显示一个“差不多”的符号或颜色）。
 */
export const MATERIAL_TYPE_ICONS: ReadonlyArray<{ value: string; label: string }> = [
  { value: 'user', label: '人物' },
  { value: 'globe', label: '世界' },
  { value: 'building', label: '组织' },
  { value: 'map-pin', label: '地点' },
  { value: 'cube', label: '物件' },
  { value: 'book', label: '设定' },
  { value: 'star', label: '重点' },
  { value: 'flash', label: '事件' },
  { value: 'shield', label: '规则' },
];

const ICON_COMPONENTS: Record<string, typeof User> = {
  user: User,
  globe: Globe,
  building: Building,
  'map-pin': MapPin,
  cube: Cube,
  book: Book,
  star: Star,
  flash: Flash,
  shield: Shield,
};

/** 白名单里的图标组件；未知/空值返回 `null`（调用方不画）。 */
export function materialTypeIcon(icon: string | null | undefined): typeof User | null {
  if (typeof icon !== 'string') return null;
  return ICON_COMPONENTS[icon] ?? null;
}

export const MATERIAL_TYPE_COLOR_TOKENS: ReadonlyArray<{ value: string; label: string }> = [
  { value: 'accent', label: '强调色' },
  { value: 'green', label: '绿' },
  { value: 'orange', label: '橙' },
  { value: 'red', label: '红' },
  { value: 'ink-2', label: '中性' },
];

/** 颜色令牌 → 静态色类（色板里真有这些类，动态拼串会被设计门挡下）。 */
const COLOR_CLASSES: Record<string, string> = {
  accent: 'text-accent',
  green: 'text-green',
  orange: 'text-orange',
  red: 'text-red',
  'ink-2': 'text-ink-2',
};

export function materialTypeColorClass(token: string | null | undefined): string | null {
  if (typeof token !== 'string') return null;
  return COLOR_CLASSES[token] ?? null;
}
