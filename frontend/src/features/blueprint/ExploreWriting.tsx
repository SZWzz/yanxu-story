import { useState } from 'react';
import { Button } from '../../components/ui/Button';

const prompts = {
  '接着想': '只讨论这段构思。顺着人物已经做出的选择，找一个值得继续追问的问题，再给两种具体的下一步。',
  '换个走向': '只讨论两种可能。用不同的动作或对白接住这个片段，写出各自对人物关系和后续情节的影响。不必制造对抗。',
  '试写这一场': '只试写这一场，约三百字，听听人物的口气。先不决定后续情节，不编排整章。',
  '展开成章纲': '只做一份可调整的章纲草案。沿用原句和留白，把还没有决定的地方列在最后。',
  '对照已有正文': '只分析已有正文和这段构思的差异。指出哪一处变化最影响后面几章，给我可以保留或调整的选项。',
};

export function ExploreWriting({
  text, title, onExplore, onCompare, disabled, currentDraft = '',
}: {
  text: string;
  onCompare?: (text: string) => void;
  title?: string;
  onExplore?: (request: string) => void;
  disabled?: boolean;
  currentDraft?: string;
}) {
  const passage = text.trim();
  const requestFor = (intent: string) => [
    currentDraft.trimEnd(), intent, '只在对话中给我候选，不修改正文、资料或已采用的蓝图。',
    title ? '围绕《' + title + '》' : '',
    passage ? '以下是我选的素材，保留原意。\n「' + passage + '」' : '请参考当前蓝图。',
  ].filter(Boolean).join('\n\n');
  const [more, setMore] = useState(false);
  const tooLong = Object.values(prompts).some(prompt => requestFor(prompt).length > 20_000);
  const primary = ['试写这一场', '换个走向'];
  return (
    <div className="flex flex-wrap items-center gap-1" role="group" aria-label="推敲写法">
      {Object.entries(prompts).filter(([label]) => more || primary.includes(label)).map(([label, intent]) => (
        <Button key={label} size="sm" variant="quiet" disabled={disabled || !onExplore || tooLong}
          onClick={() => label === '换个走向' && onCompare ? onCompare(passage) : onExplore?.(requestFor(intent))}>
          {label}
        </Button>
      ))}
      <Button size="sm" variant="quiet" aria-expanded={more} onClick={() => setMore(open => !open)}>
        {more ? '收起' : '更多写法'}
      </Button>
      {tooLong && <span role="status" className="text-meta text-orange">素材和对话草稿较长，请选一小段再试。</span>}
    </div>
  );
}
