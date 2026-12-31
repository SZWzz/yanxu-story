import { authorErrorDetail } from '../../lib/authorLabels';
import { useEffect, useRef, useState } from 'react';
import { ArrowRight } from 'iconoir-react';
import { Disclosure } from '@heroui/react';

import { Button } from '../../components/ui/Button';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { STORY_SECTION_ACTION_CLASS } from './storyActionStyles';

import {
  createStoryDisclosure,
  addStoryVisibilityGrant,
  fetchStoryDisclosures,
  fetchStoryPositions,
  fetchStoryRecordScope,
  fetchStoryVisibilityGrants,
  patchStoryDisclosure,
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

type PageLoad<T> =
  | { kind: 'loading' }
  | { kind: 'ready'; value: T[]; hasMore: boolean }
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

const NO_DISCLOSURE_POSITION = '__storyide_no_disclosure_position__';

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
  const [grants, setGrants] = useState<PageLoad<StoryVisibilityGrantRow>>({ kind: 'loading' });
  const [disclosures, setDisclosures] = useState<PageLoad<StoryDisclosureRow>>({ kind: 'loading' });
  const [loadingMoreGrants, setLoadingMoreGrants] = useState(false);
  const [loadingMoreDisclosures, setLoadingMoreDisclosures] = useState(false);
  const [positionsHasMore, setPositionsHasMore] = useState(false);
  const [loadingMorePositions, setLoadingMorePositions] = useState(false);
  const [grantPageError, setGrantPageError] = useState<string | null>(null);
  const [disclosurePageError, setDisclosurePageError] = useState<string | null>(null);
  const [positions, setPositions] = useState<StoryPositionRow[]>([]);
  const [positionsError, setPositionsError] = useState<string | null>(null);
  /** 名单改过之后重读一次：加/撤都走这个 token，不复制一份读取逻辑。 */
  const [localRefresh, setLocalRefresh] = useState(0);
  const [manageOpen, setManageOpen] = useState(false);
  const [grantCandidate, setGrantCandidate] = useState('');
  const [grantBusy, setGrantBusy] = useState(false);
  const [grantError, setGrantError] = useState<string | null>(null);
  const [disclosureEditId, setDisclosureEditId] = useState<string | null | 'new'>(null);
  const [disclosureDraft, setDisclosureDraft] = useState({ audience: 'reader', positionId: '' });
  const [disclosureBusy, setDisclosureBusy] = useState(false);
  const [disclosureError, setDisclosureError] = useState<string | null>(null);
  const [disclosureNotice, setDisclosureNotice] = useState<string | null>(null);
  const pageRequestGeneration = useRef(0);
  const positionRequestGeneration = useRef(0);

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
    const generation = ++pageRequestGeneration.current;
    setScope({ kind: 'loading' });
    setGrants({ kind: 'loading' });
    setDisclosures({ kind: 'loading' });
    setLoadingMoreGrants(false);
    setLoadingMoreDisclosures(false);
    setGrantPageError(null);
    setDisclosurePageError(null);
    void Promise.all([
      fetchStoryRecordScope(projectId, { recordType, recordId }),
      fetchStoryVisibilityGrants(projectId, { recordType, recordId, limit: 50, offset: 0 }),
      fetchStoryDisclosures(projectId, { recordType, recordId, limit: 50, offset: 0 }),
    ]).then(([scopeResult, grantsResult, disclosuresResult]) => {
      if (!live) return;
      if (scopeResult.kind === 'ok') {
        setScope({ kind: 'ready', value: scopeResult.scope });
      } else {
        setScope({ kind: 'failed', message: scopeResult.kind === 'not-found' ? '这条资料已经不在了。' : '范围判定读不到。' });
      }
      if (grantsResult.kind === 'ok') {
        setGrants({ kind: 'ready', value: grantsResult.grants, hasMore: grantsResult.hasMore });
      } else {
        setGrants({ kind: 'failed', message: '名单读不到。' });
      }
      if (disclosuresResult.kind === 'ok') {
        setDisclosures({ kind: 'ready', value: disclosuresResult.disclosures, hasMore: disclosuresResult.hasMore });
      } else {
        setDisclosures({ kind: 'failed', message: '披露读不到。' });
      }
    });
    return () => {
      live = false;
      if (pageRequestGeneration.current === generation) pageRequestGeneration.current += 1;
    };
  }, [projectId, recordType, recordId, refreshToken, localRefresh]);

  const loadMoreGrants = async () => {
    if (grants.kind !== 'ready' || !grants.hasMore || loadingMoreGrants) return;
    const generation = pageRequestGeneration.current;
    setLoadingMoreGrants(true);
    setGrantPageError(null);
    const result = await fetchStoryVisibilityGrants(projectId, {
      recordType, recordId, limit: 50, offset: grants.value.length,
    });
    if (pageRequestGeneration.current !== generation) return;
    setLoadingMoreGrants(false);
    if (result.kind === 'ok') {
      setGrants((current) => current.kind === 'ready'
        ? { kind: 'ready', value: [...current.value, ...result.grants], hasMore: result.hasMore }
        : current);
    } else {
      setGrantPageError(result.kind === 'unauthorized' ? '登录状态已失效，请重新登录后重试。' : '后续名单读不到，请重试。');
    }
  };

  const loadMoreDisclosures = async () => {
    if (disclosures.kind !== 'ready' || !disclosures.hasMore || loadingMoreDisclosures) return;
    const generation = pageRequestGeneration.current;
    setLoadingMoreDisclosures(true);
    setDisclosurePageError(null);
    const result = await fetchStoryDisclosures(projectId, {
      recordType, recordId, limit: 50, offset: disclosures.value.length,
    });
    if (pageRequestGeneration.current !== generation) return;
    setLoadingMoreDisclosures(false);
    if (result.kind === 'ok') {
      setDisclosures((current) => current.kind === 'ready'
        ? { kind: 'ready', value: [...current.value, ...result.disclosures], hasMore: result.hasMore }
        : current);
    } else {
      setDisclosurePageError(result.kind === 'unauthorized' ? '登录状态已失效，请重新登录后重试。' : '后续披露读不到，请重试。');
    }
  };

  // 位置标签只在真的有披露要画的时候才去读：绝大多数资料没有披露，不该为了两行字
  // 把故事位置整表拉一遍（详情卡里已经有别的面在读它了）。
  const disclosureRows = disclosures.kind === 'ready' ? disclosures.value : [];
  const needsPositionLabels = disclosureRows.some((row) => row.position_id !== null) || disclosureEditId !== null;
  useEffect(() => {
    const generation = ++positionRequestGeneration.current;
    if (!needsPositionLabels) {
      setPositions([]);
      setPositionsHasMore(false);
      setPositionsError(null);
      return;
    }
    let live = true;
    setPositionsHasMore(false);
    setLoadingMorePositions(false);
    void fetchStoryPositions(projectId, { limit: 100, offset: 0 }).then((result) => {
      if (!live) return;
      if (result.kind === 'ok') {
        setPositions(result.positions);
        setPositionsHasMore(result.hasMore ?? false);
        setPositionsError(null);
      } else {
        setPositionsError(result.kind === 'unauthorized' ? '登录状态已失效' : authorErrorDetail(result.detail));
      }
    });
    return () => {
      live = false;
      if (positionRequestGeneration.current === generation) positionRequestGeneration.current += 1;
    };
  }, [projectId, needsPositionLabels]);

  const loadMorePositions = async () => {
    if (!positionsHasMore || loadingMorePositions) return;
    const generation = positionRequestGeneration.current;
    setLoadingMorePositions(true);
    setPositionsError(null);
    const result = await fetchStoryPositions(projectId, { limit: 100, offset: positions.length });
    if (positionRequestGeneration.current !== generation) return;
    setLoadingMorePositions(false);
    if (result.kind === 'ok') {
      setPositions((current) => [...current, ...result.positions]);
      setPositionsHasMore(result.hasMore ?? false);
    } else {
      setPositionsError(result.kind === 'unauthorized' ? '登录状态已失效' : authorErrorDetail(result.detail));
    }
  };

  const beginDisclosureCreate = () => {
    setDisclosureDraft({ audience: 'reader', positionId: '' });
    setDisclosureError(null);
    setDisclosureNotice(null);
    setDisclosureEditId('new');
  };

  const beginDisclosureEdit = (row: StoryDisclosureRow) => {
    setDisclosureDraft({ audience: row.audience, positionId: row.position_id ?? '' });
    setDisclosureError(null);
    setDisclosureNotice(null);
    setDisclosureEditId(row.id);
  };

  const submitDisclosure = async () => {
    if (disclosureBusy || disclosureEditId === null) return;
    setDisclosureBusy(true);
    setDisclosureError(null);
    const values = {
      record_type: recordType,
      record_id: recordId,
      audience: disclosureDraft.audience,
      position_id: disclosureDraft.positionId || null,
    };
    const existing = disclosureEditId === 'new'
      ? null
      : disclosureRows.find((row) => row.id === disclosureEditId) ?? null;
    const result = existing
      ? await patchStoryDisclosure(projectId, existing.id, {
        audience: values.audience,
        position_id: values.position_id,
      }, existing.revision_id, existing.updated_at)
      : await createStoryDisclosure(projectId, values);
    setDisclosureBusy(false);
    if (result.kind === 'ok') {
      setDisclosureEditId(null);
      setDisclosureNotice('披露已保存，正在重新读取。');
      setLocalRefresh((token) => token + 1);
      return;
    }
    setDisclosureError(result.kind === 'refused'
      ? result.message
      : result.kind === 'not-found'
        ? '这条披露已不存在，请重新读取。'
        : result.kind === 'unknown-outcome'
          ? '保存结果未知；正在重新读取，请核对后再继续。'
          : result.kind === 'unauthorized'
            ? '登录状态已失效。'
            : authorErrorDetail(result.detail));
    if (result.kind === 'unknown-outcome' || result.kind === 'not-found'
      || (result.kind === 'refused' && result.code === 'revision_conflict')) {
      setDisclosureNotice(result.kind === 'unknown-outcome'
        ? '保存结果未知，已重新读取；核对结果后再继续。'
        : result.kind === 'not-found'
          ? '这条披露已经不存在，已重新读取。'
          : '披露版本已变化，已重新读取；请重新打开并核对后再编辑。');
      setLocalRefresh((token) => token + 1);
      setDisclosureEditId(null);
    }
  };

  const positionsById = new Map(positions.map((position) => [position.id, position.label]));
  // 位置标签读不到就把 id 原样说出来：猜一个「第二章末」比说不知道更坏。
  const positionLabel = (id: string | null) => (id === null ? '未标位置' : positionsById.get(id) ?? `未读到位置（${id}）`);

  const visibility = scope.kind === 'ready' ? scope.value.visibility : '';
  const limited = visibility === 'pov-limited' || visibility === 'private';
  const grantRows = grants.kind === 'ready' ? grants.value : [];
  const grantNames = grantRows.map((row) => namesById.get(row.entity_id) ?? `人物 ${row.entity_id}`);
  const disclosureAudienceOptions = [...new Map([
    ...entityOptions.map((option) => [option.id, option.label] as const),
    ...(disclosureDraft.audience !== 'reader' && !entityOptions.some((option) => option.id === disclosureDraft.audience)
      ? [[disclosureDraft.audience, namesById.get(disclosureDraft.audience) ?? `人物 ${disclosureDraft.audience}`] as const]
      : []),
  ])].filter(([id]) => id !== 'reader');

 return (
    <section aria-label="知情与披露" className="border-t border-line-soft pt-3">
      <h3 className="text-ui font-medium leading-5 text-ink">知情与披露</h3>
      <div className="mt-2">
      <section aria-label="可见性" className="grid min-w-0 grid-cols-[4rem_minmax(0,1fr)] items-start gap-4 border-b border-line-soft py-3 md:grid-cols-[7.5rem_minmax(0,1fr)]">
        <h4 className="pt-1 text-ui leading-5 text-ink-2">可见性</h4>
        <div className="min-w-0">
        {scope.kind === 'loading' ? <p className="mt-1 text-ui text-ink-3">读取范围判定中…</p> : null}
        {scope.kind === 'failed' ? <p role="alert" className="mt-1 text-ui text-red">范围判定读不到：{scope.message}</p> : null}
       {scope.kind === 'ready' ? (
          <>
            <p className="mt-1 text-ui text-ink-2">
              {visibility === ''
                ? '此类资料按故事轴与披露轴判断。'
                : VISIBILITY_LABEL[visibility] ?? `未识别的可见性：${visibility}`}
              {limited ? <span> {VISIBILITY_REASON[visibility]}</span> : null}
            </p>
            {visibility === 'pov-limited' ? (
              <div className="mt-1 flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-ui" data-testid="visibility-grants">
                <span className="text-ink-3">名单</span>
                {grants.kind === 'loading' ? '读取名单中…' : null}
                {grants.kind === 'failed' ? <span role="alert" className="text-red">{grants.message}</span> : null}
                {grants.kind === 'ready' ? (
                    grantRows.length === 0 ? (
                      '还没有点名任何人；这条资料对谁都不下发。'
                    ) : (
                      <>
                        <span>已加载 {grantRows.length} 位</span>
                        <span className="text-ink-2">{grantNames.join(' · ')}</span>
                        {grants.hasMore ? <span className="text-ink-3">名单还有更多</span> : null}
                      </>
                    )
                  ) : null}
                  <button
                    type="button"
                    aria-expanded={manageOpen}
                    onClick={() => setManageOpen((open) => !open)}
                    className="ml-auto shrink-0 text-accent-ink underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  >
                    管理
                  </button>
              </div>
            ) : null}
            <p className="mt-1 text-meta text-ink-2">模型只读取授权数量，不读取名单。</p>
          </>
        ) : null}

        {visibility === 'pov-limited' && manageOpen && scope.kind === 'ready' ? (
          <div className="mt-2 space-y-2 rounded-control border border-line bg-inset p-2 text-ui" data-testid="visibility-manage">
            <div className="flex flex-wrap items-center gap-2">
              <ProjectSelect
                label="点名给"
                ariaLabel="把这条资料点名给"
                value={grantCandidate}
                disabled={grantBusy}
                placeholder="选一个人物"
                className="w-auto min-w-36"
                labelClassName="text-ui text-ink-2"
                triggerClassName="h-7 rounded-control bg-field px-1.5 text-ui text-ink"
                options={entityOptions
                  .filter((option) => !grantRows.some((row) => row.entity_id === option.id))
                  .map((option) => ({ id: option.id, label: option.label }))}
                onChange={(value) => setGrantCandidate(value ?? '')}
              />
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
            {grants.kind === 'ready' && grants.hasMore ? (
              <Button size="xs" variant="quiet" disabled={loadingMoreGrants} onClick={() => void loadMoreGrants()}>
                {loadingMoreGrants ? '正在读取…' : '加载更多名单'}
              </Button>
            ) : null}
            {grantPageError ? <p role="alert" className="text-red">{grantPageError}</p> : null}
            {grantError ? <p role="alert" className="text-red">名单没有改成功：{grantError}</p> : null}
          </div>
        ) : null}

        </div>
      </section>

      <section aria-label="披露" className="grid min-w-0 grid-cols-[4rem_minmax(0,1fr)] items-start gap-4 border-b border-line-soft py-3 md:grid-cols-[7.5rem_minmax(0,1fr)]">
        <h4 className="pt-1 text-ui leading-5 text-ink-2">披露</h4>
        <div className="min-w-0">
        <div className="flex items-center justify-end gap-2">
          {disclosureEditId === null ? <Button size="xs" variant="quiet" className={STORY_SECTION_ACTION_CLASS} disabled={disclosures.kind !== 'ready'} onClick={beginDisclosureCreate}>登记披露</Button> : null}
        </div>
        {disclosures.kind === 'loading' ? <p className="mt-1 text-ui text-ink-3">读取披露中…</p> : null}
        {disclosures.kind === 'failed' ? <p role="alert" className="mt-1 text-ui text-red">披露读不到：{disclosures.message}</p> : null}
        {disclosureNotice ? <p role="status" className="mt-1 text-ui text-ink-2">{disclosureNotice}</p> : null}
        {disclosures.kind === 'ready' && disclosures.value.length === 0 ? (
          <p className="mt-1 text-ui text-ink-3">还没有登记披露；这不等于「没人知道」。</p>
        ) : null}
        {disclosures.kind === 'ready' && disclosures.value.length > 0 ? (
          <dl className="mt-1 space-y-1 text-ui">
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
                  <Button size="xs" variant="quiet" className="ml-2" disabled={disclosureEditId !== null} onClick={() => beginDisclosureEdit(row)}>编辑</Button>
                </dd>
              </div>
            ))}
          </dl>
        ) : null}
        {disclosures.kind === 'ready' && disclosures.hasMore ? (
          <Button size="xs" variant="quiet" className="mt-1" disabled={loadingMoreDisclosures} onClick={() => void loadMoreDisclosures()}>
            {loadingMoreDisclosures ? '正在读取…' : '加载更多披露'}
          </Button>
        ) : null}
        {disclosurePageError ? <p role="alert" className="mt-1 text-ui text-red">{disclosurePageError}</p> : null}
        {positionsHasMore ? (
          <Button size="xs" variant="quiet" className="mt-1" disabled={loadingMorePositions} onClick={() => void loadMorePositions()}>
            {loadingMorePositions ? '正在读取故事位置…' : '加载更多故事位置'}
          </Button>
        ) : null}
        {disclosureEditId !== null ? (
          <div className="mt-2 grid gap-2 rounded-control border border-line bg-inset p-2 text-ui sm:grid-cols-2" aria-label={disclosureEditId === 'new' ? '登记披露表单' : '编辑披露表单'}>
            <ProjectSelect
              label="谁知道"
              ariaLabel="披露对象"
              value={disclosureDraft.audience}
              disabled={disclosureBusy}
              options={[
                { id: 'reader', label: '读者' },
                ...disclosureAudienceOptions.map(([id, label]) => ({ id, label })),
              ]}
              onChange={(audience) => setDisclosureDraft((current) => ({ ...current, audience: audience ?? '' }))}
            />
            <ProjectSelect
              label="披露位置"
              ariaLabel="披露位置"
              value={disclosureDraft.positionId || NO_DISCLOSURE_POSITION}
              disabled={disclosureBusy || positionsError !== null}
              placeholder="未标位置"
              options={[
                { id: NO_DISCLOSURE_POSITION, label: '未标位置' },
                ...positions.map((position) => ({ id: position.id, label: position.label })),
                ...(disclosureDraft.positionId !== '' && !positions.some((position) => position.id === disclosureDraft.positionId)
                  ? [{ id: disclosureDraft.positionId, label: positionLabel(disclosureDraft.positionId), disabled: true }]
                  : []),
              ]}
              onChange={(positionId) => setDisclosureDraft((current) => ({
                ...current,
                positionId: positionId === NO_DISCLOSURE_POSITION ? '' : positionId ?? '',
              }))}
            />
            {positionsError ? <p role="alert" className="sm:col-span-2 text-red">故事位置读不到：{positionsError}</p> : null}
            {disclosureError ? <p role="alert" className="sm:col-span-2 text-red">披露没有保存：{disclosureError}</p> : null}
            <div className="flex gap-2 sm:col-span-2">
              <Button size="xs" disabled={disclosureBusy || disclosureDraft.audience === ''} onClick={() => void submitDisclosure()}>
                {disclosureBusy ? '正在保存…' : '保存披露'}
              </Button>
              <Button size="xs" variant="quiet" disabled={disclosureBusy} onClick={() => { setDisclosureEditId(null); setDisclosureError(null); }}>取消</Button>
            </div>
          </div>
        ) : null}
        <Disclosure className="mt-1 text-meta text-ink-3">
          <Disclosure.Heading>
            <Disclosure.Trigger className="flex w-fit items-center gap-1 rounded-control text-accent-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
              查看故事轴与披露轴说明
              <Disclosure.Indicator />
            </Disclosure.Trigger>
          </Disclosure.Heading>
          <Disclosure.Content>
            <Disclosure.Body className="mt-1 space-y-1 motion-reduce:transition-none">
              {visibility === '' ? <p>这一类资料没有逐条可见性；按故事轴与披露轴判。</p> : null}
              <p>只有你能查看名单。助手只知道可见范围和人数，看不到名单上的名字。</p>
              <p>披露轴与故事轴分开记——故事轴记「事情发生在哪一幕」，披露轴记「谁在第几幕知道」。两轴合用一个数，插叙就永远判不可用。</p>
            </Disclosure.Body>
          </Disclosure.Content>
        </Disclosure>
        </div>
      </section>
      </div>
    </section>
  );
}
