import { useEffect, useState } from 'react';
import { ArrowRight } from 'iconoir-react';

import { Button } from '../../components/ui/Button';

import {
  addStoryVisibilityGrant,
  fetchStoryDisclosures,
  fetchStoryPositions,
  fetchStoryRecordScope,
  fetchStoryVisibilityGrants,
  removeStoryVisibilityGrant,
  type StoryDisclosureRow,
  type StoryPositionRow,
  type StoryRecordScope,
  type StoryVisibilityGrantRow,
} from '../../services/story';

/**
 * 详情卡尾部的两条只读事实：「可见性」与「披露」。
 *
 * 三条界线：
 * 1. 判定只有服务端那一处（`GET /story/scope`）。这里不重算一遍「这个人能不能看」；
 *    `visibility` 空串说的是**这一类资料没有逐条可见性**（今天只有关系带这一列），
 *    不是「公开」——两者写成同一句话就是撒谎。
 * 2. 名单是**作者侧数据**：名字只画在作者眼前的这块屏幕上；模型那一面只拿得到
 *    `visibility` 与 `pov_grant_count`（报数不报名）。
 * 3. 披露轴与故事轴是两个数：这里的行说「谁在第几幕知道」，不是「事情发生在第几幕」。
 */

type Load<T> =
  | { kind: 'loading' }
  | { kind: 'ready'; value: T }
  | { kind: 'failed'; message: string };

const VISIBILITY_LABEL: Record<string, string> = {
  public: '公开',
  'pov-limited': '仅指名',
  private: '不公开',
};

/** 受限时给一句文本理由；这是界面的解释，判定本身仍在服务端。 */
const VISIBILITY_REASON: Record<string, string> = {
  'pov-limited': '这条资料只有名单里点名的人能用；其余资料沿用「公开」。',
  private: '这条资料不进任何模型输入，作者档也一样。',
};

export function EntityScopeSections({
  projectId,
  recordType,
  recordId,
  namesById,
  entityOptions = [],
  refreshToken,
}: {
  projectId: string;
  recordType: string;
  recordId: string;
  namesById: ReadonlyMap<string, string>;
  /** 「管理」里能点名的人。名单是作者侧数据，只在本机界面上出现。 */
  entityOptions?: ReadonlyArray<{ id: string; label: string }>;
  /** 详情卡保存一次就该重读；不然刚改过的名单还挂在上一版上。 */
  refreshToken: number;
}) {
  const [scope, setScope] = useState<Load<StoryRecordScope>>({ kind: 'loading' });
  const [grants, setGrants] = useState<Load<StoryVisibilityGrantRow[]>>({ kind: 'loading' });
  const [disclosures, setDisclosures] = useState<Load<StoryDisclosureRow[]>>({ kind: 'loading' });
  const [positions, setPositions] = useState<StoryPositionRow[]>([]);
  /** 名单改过之后重读一次：加/撤都走这个 token，不复制一份读取逻辑。 */
  const [localRefresh, setLocalRefresh] = useState(0);
  const [manageOpen, setManageOpen] = useState(false);
  const [grantCandidate, setGrantCandidate] = useState('');
  const [grantBusy, setGrantBusy] = useState(false);
  const [grantError, setGrantError] = useState<string | null>(null);

  async function grant(entityId: string) {
    setGrantBusy(true);
    setGrantError(null);
    const result = await addStoryVisibilityGrant(projectId, { recordType, recordId, entityId });
    setGrantBusy(false);
    if (result.kind === 'ok') {
      setGrantCandidate('');
      setLocalRefresh((token) => token + 1);
      return;
    }
    setGrantError(result.kind === 'refused' ? result.message : '名单没有写进去。');
  }

  async function revoke(grantId: string) {
    setGrantBusy(true);
    setGrantError(null);
    const result = await removeStoryVisibilityGrant(projectId, grantId);
    setGrantBusy(false);
    if (result.kind === 'ok') {
      setLocalRefresh((token) => token + 1);
      return;
    }
    setGrantError(result.kind === 'refused' ? result.message : '撤名没有送达。');
  }

  useEffect(() => {
    let live = true;
    setScope({ kind: 'loading' });
    setGrants({ kind: 'loading' });
    setDisclosures({ kind: 'loading' });
    void Promise.all([
      fetchStoryRecordScope(projectId, { recordType, recordId }),
      fetchStoryVisibilityGrants(projectId, { recordType, recordId }),
      fetchStoryDisclosures(projectId, { recordType, recordId }),
    ]).then(([scopeResult, grantsResult, disclosuresResult]) => {
      if (!live) return;
      if (scopeResult.kind === 'ok') {
        setScope({ kind: 'ready', value: scopeResult.scope });
      } else {
        setScope({ kind: 'failed', message: scopeResult.kind === 'not-found' ? '这条资料已经不在了。' : '范围判定读不到。' });
      }
      if (grantsResult.kind === 'ok') {
        setGrants({ kind: 'ready', value: grantsResult.grants });
      } else {
        setGrants({ kind: 'failed', message: '名单读不到。' });
      }
      if (disclosuresResult.kind === 'ok') {
        setDisclosures({ kind: 'ready', value: disclosuresResult.disclosures });
      } else {
        setDisclosures({ kind: 'failed', message: '披露读不到。' });
      }
    });
    return () => {
      live = false;
    };
  }, [projectId, recordType, recordId, refreshToken, localRefresh]);

  // 位置标签只在真的有披露要画的时候才去读：绝大多数资料没有披露，不该为了两行字
  // 把故事位置整表拉一遍（详情卡里已经有别的面在读它了）。
  const disclosureRows = disclosures.kind === 'ready' ? disclosures.value : [];
  const needsPositionLabels = disclosureRows.some((row) => row.position_id !== null);
  useEffect(() => {
    if (!needsPositionLabels) return;
    let live = true;
    void fetchStoryPositions(projectId, { limit: 100 }).then((result) => {
      if (live && result.kind === 'ok') setPositions(result.positions);
    });
    return () => {
      live = false;
    };
  }, [projectId, needsPositionLabels]);

  const positionsById = new Map(positions.map((position) => [position.id, position.label]));
  // 位置标签读不到就把 id 原样说出来：猜一个「第二章末」比说不知道更坏。
  const positionLabel = (id: string | null) => (id === null ? '未标位置' : positionsById.get(id) ?? `未读到位置（${id}）`);

  const visibility = scope.kind === 'ready' ? scope.value.visibility : '';
  const limited = visibility === 'pov-limited' || visibility === 'private';
  const grantRows = grants.kind === 'ready' ? grants.value : [];
  const grantNames = grantRows.map((row) => namesById.get(row.entity_id) ?? `人物 ${row.entity_id}`);

  return (
    <>
      <section aria-label="可见性">
        <h3 className="text-[12px] text-ink-3">可见性</h3>
        {scope.kind === 'loading' ? <p className="mt-1 text-[12px] text-ink-3">读取范围判定中…</p> : null}
        {scope.kind === 'failed' ? <p role="alert" className="mt-1 text-[12px] text-red">范围判定读不到：{scope.message}</p> : null}
        {scope.kind === 'ready' ? (
          <dl className="mt-1 space-y-1 text-[12px]">
            <div className="flex items-start gap-2">
              <ArrowRight className="mt-1 size-3 shrink-0 text-ink-3" aria-hidden />
              <dt className="w-16 shrink-0 text-ink-3">可见性</dt>
              <dd className="min-w-0 flex-1">
                {visibility === ''
                  ? '这一类资料没有逐条可见性；按故事轴与披露轴判。'
                  : VISIBILITY_LABEL[visibility] ?? `未识别的可见性：${visibility}`}
                {limited ? <span className="text-ink-2"> {VISIBILITY_REASON[visibility]}</span> : null}
              </dd>
            </div>
            {visibility === 'pov-limited' ? (
              <div className="flex items-start gap-2" data-testid="visibility-grants">
                <ArrowRight className="mt-1 size-3 shrink-0 text-ink-3" aria-hidden />
                <dt className="w-16 shrink-0 text-ink-3">名单</dt>
                <dd className="flex min-w-0 flex-1 flex-wrap items-center gap-x-2 gap-y-1">
                  {grants.kind === 'loading' ? '读取名单中…' : null}
                  {grants.kind === 'failed' ? <span role="alert" className="text-red">{grants.message}</span> : null}
                  {grants.kind === 'ready' ? (
                    grantRows.length === 0 ? (
                      '还没有点名任何人；这条资料对谁都不下发。'
                    ) : (
                      <>
                        <span>{grantRows.length} 位</span>
                        <span className="text-ink-2">{grantNames.join(' · ')}</span>
                      </>
                    )
                  ) : null}
                  <button
                    type="button"
                    aria-expanded={manageOpen}
                    onClick={() => setManageOpen((open) => !open)}
                    className="ml-auto shrink-0 text-accent-ink underline"
                  >
                    管理
                  </button>
                </dd>
              </div>
            ) : null}
          </dl>
        ) : null}

        {visibility === 'pov-limited' && manageOpen && scope.kind === 'ready' ? (
          <div className="mt-2 space-y-2 rounded-control border border-line bg-inset p-2 text-[12px]" data-testid="visibility-manage">
            <div className="flex flex-wrap items-center gap-2">
              <label className="flex items-center gap-1 text-ink-2">
                点名给
                <select
                  aria-label="把这条资料点名给"
                  value={grantCandidate}
                  onChange={(event) => setGrantCandidate(event.target.value)}
                  className="h-7 rounded-control bg-field px-1.5 text-[12px] text-ink"
                >
                  <option value="">选一个人物</option>
                  {entityOptions
                    .filter((option) => !grantRows.some((row) => row.entity_id === option.id))
                    .map((option) => (
                      <option key={option.id} value={option.id}>
                        {option.label}
                      </option>
                    ))}
                </select>
              </label>
              <Button size="xs" disabled={grantBusy || grantCandidate === ''} onClick={() => void grant(grantCandidate)}>
                加入名单
              </Button>
            </div>
            {grantRows.length > 0 ? (
              <ul className="space-y-1">
                {grantRows.map((row) => (
                  <li key={row.id} className="flex items-center gap-2">
                    <span className="min-w-0 flex-1 truncate">
                      {namesById.get(row.entity_id) ?? `人物 ${row.entity_id}`}
                    </span>
                    <Button size="xs" variant="quiet" disabled={grantBusy} onClick={() => void revoke(row.id)}>
                      撤下
                    </Button>
                  </li>
                ))}
              </ul>
            ) : null}
            {grantError ? <p role="alert" className="text-red">名单没有改成功：{grantError}</p> : null}
          </div>
        ) : null}

        <p className="mt-1 text-[11px] text-ink-3">
          名单是作者侧数据：模型只拿到 visibility 与 pov_grant_count（报数不报名），名字不会进上下文。
        </p>
      </section>

      <section aria-label="披露">
        <h3 className="text-[12px] text-ink-3">披露</h3>
        {disclosures.kind === 'loading' ? <p className="mt-1 text-[12px] text-ink-3">读取披露中…</p> : null}
        {disclosures.kind === 'failed' ? <p role="alert" className="mt-1 text-[12px] text-red">披露读不到：{disclosures.message}</p> : null}
        {disclosures.kind === 'ready' && disclosures.value.length === 0 ? (
          <p className="mt-1 text-[12px] text-ink-3">还没有登记披露；这不等于「没人知道」。</p>
        ) : null}
        {disclosures.kind === 'ready' && disclosures.value.length > 0 ? (
          <dl className="mt-1 space-y-1 text-[12px]">
            {disclosures.value.map((row) => (
              <div key={row.id} className="flex items-start gap-2">
                <ArrowRight className="mt-1 size-3 shrink-0 text-ink-3" aria-hidden />
                <dt className="w-16 shrink-0 truncate text-ink-3">
                  {row.audience === 'reader' ? '读者' : namesById.get(row.audience) ?? `人物 ${row.audience}`}
                </dt>
                <dd className="min-w-0 flex-1">
                  {positionLabel(row.position_id)}
                  <span className="text-ink-3">
                    {row.audience === 'reader' ? ' 读者读到这里时知道这件事。' : ' 这个人物在这里被告知。'}
                  </span>
                </dd>
              </div>
            ))}
          </dl>
        ) : null}
        <p className="mt-1 text-[11px] text-ink-3">
          披露轴与故事轴分开记——故事轴记「事情发生在哪一幕」，披露轴记「谁在第几幕知道」。两轴合用一个数，插叙就永远判不可用。
        </p>
      </section>
    </>
  );
}
