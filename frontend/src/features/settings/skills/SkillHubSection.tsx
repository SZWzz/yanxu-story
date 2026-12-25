import { Button } from '../../../components/ui/Button';
import type { SkillStoreCandidate } from '../../../services/skills';

export function SkillHubSection({
  query,
  message,
  results,
  busy,
  onQueryChange,
  onSearch,
  onClear,
  onStageCandidate,
}: {
  query: string;
  message: string | null;
  results: SkillStoreCandidate[] | null;
  busy: boolean;
  onQueryChange: (next: string) => void;
  onSearch: () => void;
  onClear: () => void;
  onStageCandidate: (candidate: SkillStoreCandidate) => void;
}) {
  return (
    <section aria-label="从 SkillHub 查找" className="space-y-2 rounded-card border border-line bg-surface p-4">
      <h3 className="text-ui font-semibold text-ink">从 SkillHub 查找技能</h3>
      <p className="text-meta text-ink-3">在 SkillHub 商店搜索候选；选中后由宿主下载到私有暂存区并校验，再走上面的安装预览与确认。列表只是候选，不是已校验的包。</p>
      <form
        className="flex flex-wrap gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          onSearch();
        }}
      >
        <input
          aria-label="搜索 SkillHub"
          className="min-w-[160px] flex-1 rounded-control border border-line bg-field p-2 text-ui text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          placeholder="例如：拆小说、写大纲"
          value={query}
          onChange={(event) => onQueryChange(event.target.value)}
        />
        <Button type="submit" size="sm" variant="secondary" disabled={busy || !query.trim()}>搜索 SkillHub</Button>
        {query || results !== null || message !== null ? (
          <Button type="button" size="sm" variant="quiet" disabled={busy} onClick={onClear}>清空搜索</Button>
        ) : null}
      </form>
      {message ? <p role="status" className="text-meta text-ink-2">{message}</p> : null}
      {results?.length ? (
        <ul aria-label="SkillHub 候选" className="space-y-2">
          {results.map((candidate) => (
            <li key={candidate.coordinate} className="flex flex-wrap items-start justify-between gap-2 rounded-control border border-line bg-field p-2">
              <div className="min-w-0 flex-1 text-ui text-ink">
                <p className="font-medium">{candidate.name || candidate.slug} <span className="font-mono text-meta text-ink-3">{candidate.coordinate}{candidate.version ? ` · v${candidate.version}` : ''}</span></p>
                {candidate.description ? <p className="text-meta text-ink-2">{candidate.description}</p> : null}
                <p className="text-meta text-ink-3">{candidate.publisher || '发布者未知'}{candidate.publisher_verified ? '（认证）' : ''} · 下载 {candidate.downloads}</p>
              </div>
              <Button size="xs" variant="secondary" disabled={busy} onClick={() => onStageCandidate(candidate)}>下载并预览</Button>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}
