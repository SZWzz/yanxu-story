import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('./services', async original => ({
  ...await original<typeof import('./services')>(),
  fetchBlueprintDrafts: vi.fn(), fetchBlueprintDraft: vi.fn(), fetchBlueprintOperation: vi.fn(),
  saveBlueprintDraft: vi.fn(), adoptBlueprintDraft: vi.fn(), rejectBlueprintProposal: vi.fn(),
}));
vi.mock('../../services/version', () => ({ fetchPendingProposals: vi.fn() }));
vi.mock('../../services/story', async original => ({
  ...await original<typeof import('../../services/story')>(),
  fetchThreads: vi.fn(async () => ({ kind: 'ok', threads: [] })),
}));

import { fetchPendingProposals, type PendingProposal } from '../../services/version';
import { recoveryStore } from '../../services/recovery';
import { BlueprintEditor } from './BlueprintEditor';
import { useBlueprintStore } from './state';
import { blueprintEditorIdentity, loadEditorDraft, removeEditorDraft, useEditorDrafts } from './editorDrafts';
import { adoptBlueprintDraft, fetchBlueprintDraft, fetchBlueprintDrafts, fetchBlueprintOperation, rejectBlueprintProposal, saveBlueprintDraft } from './services';
import type { BlueprintCurrent, BlueprintDraftDetail, BookBlueprintContent, ChapterBlueprintContent } from './types';

const book: BookBlueprintContent = {
  kind: 'book', premise: '晚饭', structure: '  她把包挂好。\r\n\r\n> 末班船', themes: '', synopsis: '', style_requirements: '',
  author_notes: '保留汽笛', references: [], thread_plans: [], chapter_notes: [],
};
const project = 'dinner';
const identity = blueprintEditorIdentity(project, 'book');
const current: BlueprintCurrent = {
  project_id: project, scope: { kind:'book' }, content: book, alignment: 'adopted',
  target_ref: { scope_key:'book', current_content_hash:'now', adopted_revision_id:'r1', book_revision_id:'r1', book_hash:null },
  content_hash:'now', adopted_revision_id:'r1', chapter_revision_id:null, chapter_updated_at:null, draft_source:null, diagnostics:[],
};
const suggestion: BlueprintDraftDetail = {
  id:'p1', revision:3, status:'proposed', origin:'ai', scope_key:'book', content_hash:'p1-hash',
  base_content_hash:'now', base_adopted_revision_id:'r1', base_book_revision_id:'r1',
  content:{...book, structure:'她把包挂好。父亲揭开锅盖。'}, source:null, dependency:{},
  freshness:{state:'fresh'}, created_at:'2026-12-31T09:00:00Z', updated_at:'2026-12-31T09:00:00Z',
};
const labels = { heading: '全书大纲', alignment: null };
function outline(content: BookBlueprintContent, edit: (next:BookBlueprintContent) => void, disabled:boolean) {
  return <textarea aria-label="自由原文" disabled={disabled} value={content.structure}
    onChange={e => edit({...content, structure:e.currentTarget.value})}/>;
}
function openBook(onRefresh = vi.fn()) {
  return render(<BlueprintEditor projectId={project} current={current} onRefresh={onRefresh} presentation={labels} outline={outline}/>);
}
async function ready() {
  const field = await screen.findByLabelText('自由原文') as HTMLTextAreaElement;
  await waitFor(() => expect(field.disabled).toBe(false));
  return field;
}
function btn(name: string) { return screen.getByRole('button', {name}) as HTMLButtonElement; }
function click(name:string) { fireEvent.click(btn(name)); }
function stage(...rows:BlueprintDraftDetail[]) {
  vi.mocked(fetchPendingProposals).mockResolvedValue({kind:'ok',proposals: rows.map(draft => ({
    ...draft, scope_kind:'book', chapter_id:null, scope_label:'全书大纲',
  } as PendingProposal))});
  vi.mocked(fetchBlueprintDraft).mockImplementation(async (_p, id) => {
    const value = rows.find(row => row.id === id);
    return value ? { kind:'ok', value } : {kind:'not-found'};
  });
}
beforeEach(async () => {
  vi.resetAllMocks();
  useBlueprintStore.getState().reset();
  useEditorDrafts.getState().reset();
  for (const row of await recoveryStore.list(project)) await recoveryStore.remove(project, row.documentId);
  await removeEditorDraft(identity);
  stage();
  vi.mocked(fetchBlueprintDrafts).mockImplementation(async (project_id,scope_key) => ({
    kind:'ok',value:{project_id,scope_key,items:[],next_cursor:null,has_more:false},
  }));
  vi.mocked(saveBlueprintDraft).mockImplementation(async (project_id, req) => ({
    kind:'ok', value:{project_id,scope_key:req.scope_key,operation_id:req.operation_id, draft_id:'copy1',revision:1,
      content_hash:'copy1-hash',base_content_hash:'now',status:'editing',updated_at:''},
  }));
  vi.mocked(adoptBlueprintDraft).mockImplementation(async (project_id, req) => ({
    kind:'ok', value:{project_id,scope_key:'book',operation_id:req.operation_id,revision_id:'r2',
      adopted_from_draft_id:req.draft_id,content_hash:req.draft_id === 'p1' ? 'p1-hash':'copy1-hash'},
  }));
});

describe('P0/P1 planning manuscript', () => {
  it('有建议时先按原编号核对，作者可保留建议并另拟一版，超长素材禁止预填', async () => {
    stage(suggestion);
    const open = vi.fn();
    render(<BlueprintEditor projectId={project} current={{...current,book_settings_available:true}} onOpenBookTask={open}
      onRefresh={vi.fn()} presentation={labels} outline={outline}/>);
    await ready();
    click('全书设定');
    await screen.findByRole('button',{name:'先审阅待审稿'});
    click('先审阅待审稿');
    await screen.findByTestId('blueprint-suggestion-review');
    expect(fetchPendingProposals).toHaveBeenCalledWith(project,{scopeKey:'book',draftId:'p1'});
    const panel = within(screen.getByRole('group',{name:'选择全书设定'}));
    fireEvent.click(panel.getByRole('checkbox',{name:'主题'}));
    expect(btn('只拟这几项').disabled).toBe(true);
    fireEvent.click(panel.getByLabelText('以已采用版为基础另拟'));
    expect(btn('只拟这几项').disabled).toBe(false);
    fireEvent.change(screen.getByRole('textbox',{name:'创作前提'}), {target:{value:'长'.repeat(20_000)}});
    fireEvent.click(panel.getByRole('checkbox',{name:/创作前提.*未采用/}));
    expect(panel.getByText(/超过 20,000 字/)).toBeTruthy();
    expect(btn('只拟这几项').disabled).toBe(true);
    expect(btn('和助手讨论').disabled).toBe(true);
    expect(open).not.toHaveBeenCalled();
  });
  it('opens old chapter content for writing and preserves every field when saving direction alone', async () => {
    const chapter: ChapterBlueprintContent = {
      kind:'chapter',title:'晚饭',purpose:'试探',goals:[{id:'g1',text:'汽笛'}],outline:[{id:'o1',text:'雨声'}],
      direction:'灯下',conflict_and_emotion:'',author_notes:'停一下',pov_entity_id:null,participant_entity_ids:[],
      thread_plans:[],references:[],scene_beats:[{id:'old',title:'汽笛',beat_kind:'留白',action:'添饭',subtext:'想留下'}],
      plugin_fields:{shared:{custom:'保留这句'}},
    } as ChapterBlueprintContent;
    render(<BlueprintEditor projectId={project} current={{...current,scope:{kind:'chapter',chapter_id:'2'},
      target_ref:{...current.target_ref,scope_key:'chapter:2'},content:chapter}}
      onRefresh={vi.fn()} presentation={{...labels,onOpenDocument:vi.fn(),chapterActions:<button>更多工具</button>}}/>);
    const field = await screen.findByDisplayValue('灯下') as HTMLTextAreaElement;
    await waitFor(() => expect(field.disabled).toBe(false));
    expect(btn('打开正文')).toBeTruthy();
    click('更多');
    expect(btn('更多工具')).toBeTruthy();
    click('更多');
    fireEvent.change(field,{target:{value:'灯下多了一双筷子。'}});
    click('保存草稿');
    await waitFor(() => expect(saveBlueprintDraft).toHaveBeenCalledWith(project,expect.objectContaining({
      scope_key:'chapter:2',content:{...chapter,direction:'灯下多了一双筷子。'},
    })));
    expect(adoptBlueprintDraft).not.toHaveBeenCalled();
  });

  it('reviews the entire shared book draft before adoption and invalidates the preview on edit', async () => {
    openBook();
    const field = await ready();
    fireEvent.change(field,{target:{value:'她留下。'}});
    fireEvent.click(screen.getByText('全书设定'));
    expect(screen.queryByLabelText('整体结构')).toBeNull();
    fireEvent.change(screen.getByLabelText('创作前提'),{target:{value:'两双筷子'}});
    click('核对并采用');
    expect(screen.getByTestId('blueprint-manual-review').textContent).toContain('两双筷子');
    expect(screen.getByTestId('blueprint-manual-review').textContent).toContain('她留下。');
    expect(saveBlueprintDraft).not.toHaveBeenCalled();
    fireEvent.change(field,{target:{value:'她又坐了下来。'}});
    expect(screen.queryByRole('button',{name:'采用这版'})).toBeNull();
    click('核对并采用');
    click('采用这版');
    await waitFor(() => expect(adoptBlueprintDraft).toHaveBeenCalledTimes(1));
    expect(saveBlueprintDraft).toHaveBeenCalledWith(project,expect.objectContaining({content:{...book,premise:'两双筷子',structure:'她又坐了下来。'}}));
  });

  it('keeps a draft on return and discards only after confirmation naming the scope', async () => {
    openBook();
    fireEvent.change(await ready(),{target:{value:'别删掉这句。'}});
    click('更多');
    click('返回阅读');
    expect(useEditorDrafts.getState().read(identity)?.dirty).toBe(true);
    click('继续写');
    expect((await ready()).value).toBe('别删掉这句。');
    click('更多');
    click('放弃这次修改');
    expect(screen.getByRole('alertdialog').textContent).toContain('全书大纲');
    click('取消');
    expect((await ready()).value).toBe('别删掉这句。');
    click('更多');
    click('放弃这次修改');
    click('确认放弃');
    expect((await ready()).value).toBe(book.structure.replaceAll('\r',''));
    expect(await loadEditorDraft(identity)).toBeNull();
  });

  it('shows retry and copy when local persistence fails and claims success only after a write', async () => {
    openBook();
    const field = await ready();
    const save = vi.spyOn(recoveryStore,'save').mockRejectedValueOnce(new Error('quota'));
    try {
      fireEvent.change(field,{target:{value:'临时一句'}});
      expect(screen.queryByText('本机已记下')).toBeNull();
      await screen.findByRole('button',{name:'重试保存'});
      expect(btn('复制文字')).toBeTruthy();
      click('重试保存');
      expect(await screen.findByText('仅当前窗口保留')).toBeTruthy();
      expect((await loadEditorDraft(identity))?.content).toMatchObject({structure:'临时一句'});
    } finally { save.mockRestore(); }
  });

  it('can save a conflicting manual draft as a new copy without patching the old revision again', async () => {
    useEditorDrafts.getState().seed(identity,{content:book,baseContentHash:'now',baseAdoptedRevisionId:'r1',
      serverDraftId:'old',serverRevision:3,serverContentHash:'draft-old'});
    vi.mocked(saveBlueprintDraft).mockResolvedValueOnce({kind:'conflict',code:'draft_conflict',message:'另一处已改。'});
    openBook();
    fireEvent.change(await ready(),{target:{value:'新句'}});
    click('保存草稿');
    fireEvent.click(await screen.findByRole('button',{name:'另存为新草稿'}));
    await waitFor(() => expect(saveBlueprintDraft).toHaveBeenCalledTimes(2));
    expect(vi.mocked(saveBlueprintDraft).mock.calls[1][1]).toMatchObject({draft_id:null,expected_draft_revision:null});
  });
});

describe('P2 review in place', () => {
  it('sets a suggestion aside, then opens an independent editable draft without adopting or rejecting', async () => {
    stage(suggestion);
    openBook();
    const field = await ready();
    fireEvent.click(await screen.findByRole('button',{name:'助手建议'}));
    await screen.findByText('这次只改了全书大纲。');
    expect(screen.getByTestId('blueprint-suggestion-review').textContent).toContain('父亲揭开锅盖。');
    click('先放下');
    expect(screen.queryByTestId('blueprint-suggestion-review')).toBeNull();
    expect(field.value).not.toContain('锅盖');
    click('助手建议');
    fireEvent.click(await screen.findByRole('button',{name:'继续改'}));
    expect(field.value).toContain('锅盖');
    expect(useEditorDrafts.getState().read(identity)).toMatchObject({dirty:true,serverDraftId:null});
    expect(adoptBlueprintDraft).not.toHaveBeenCalled();
    expect(rejectBlueprintProposal).not.toHaveBeenCalled();
  });

  it('renders nested and extension changes in full and adopts the reviewed target once', async () => {
    stage({...suggestion, content:{...book,
      plugin_fields:{plugin:{custom:'第十五行也必须看得见',all:Array.from({length:17},(_,i)=>'片段'+i)}},
    } as BookBlueprintContent});
    const refresh = vi.fn();
    openBook(refresh);
    fireEvent.click(await screen.findByRole('button',{name:'助手建议'}));
    const adopt = await screen.findByRole('button',{name:'采用这版'});
    expect(screen.getByTestId('blueprint-suggestion-review').textContent).toContain('第十五行也必须看得见');
    expect(screen.getByTestId('blueprint-suggestion-review').textContent).toContain('片段16');
    act(() => { fireEvent.click(adopt); fireEvent.click(adopt); });
    await waitFor(() => expect(refresh).toHaveBeenCalled());
    expect(adoptBlueprintDraft).toHaveBeenCalledTimes(1);
    expect(adoptBlueprintDraft).toHaveBeenCalledWith(project,expect.objectContaining({
      draft_id:'p1',expected_draft_revision:3,expected_current_hash:'now',expected_adopted_revision_id:'r1',
    }));
  });

  it('never replaces local edits with a stale suggestion, keeps both through a separate new draft', async () => {
    stage({...suggestion,freshness:{state:'stale'}});
    openBook();
    const field = await ready();
    fireEvent.change(field,{target:{value:'作者的想法。'}});
    fireEvent.click(await screen.findByRole('button',{name:'助手建议'}));
    const review = await screen.findByTestId('blueprint-suggestion-review');
    expect(within(review).queryByRole('button',{name:'采用这版'})).toBeNull();
    fireEvent.click(await within(review).findByRole('button',{name:'另存为新草稿'}));
    await waitFor(() => expect(saveBlueprintDraft).toHaveBeenCalledTimes(1));
    expect(vi.mocked(saveBlueprintDraft).mock.calls[0][1]).toMatchObject({content:suggestion.content,draft_id:null});
    expect(field.value).toBe('作者的想法。');
    expect(adoptBlueprintDraft).not.toHaveBeenCalled();
    expect(rejectBlueprintProposal).not.toHaveBeenCalled();
  });

  it('freezes an uncertain decision through reload and checks the exact operation without sending again', async () => {
    stage(suggestion);
    vi.mocked(adoptBlueprintDraft).mockResolvedValueOnce({kind:'unknown',detail:'network'});
    const view = openBook();
    fireEvent.click(await screen.findByRole('button',{name:'助手建议'}));
    fireEvent.click(await screen.findByRole('button',{name:'采用这版'}));
    await screen.findByRole('button',{name:'核对结果'});
    const operation_id=vi.mocked(adoptBlueprintDraft).mock.calls[0][1].operation_id;
    view.unmount();
    useEditorDrafts.getState().reset();
    stage();
    openBook();
    vi.mocked(fetchBlueprintOperation).mockResolvedValueOnce({kind:'ok',value:{project_id:project,operation_id,
      status:'applied',kind:'adopt',receipt:{project_id:project,operation_id,adopted_from_draft_id:'p1',
        revision_id:'r2',scope_key:'book',content_hash:'p1-hash'}}});
    fireEvent.click(await screen.findByRole('button',{name:'核对结果'}));
    await waitFor(() => expect(fetchBlueprintOperation).toHaveBeenCalledWith(project,operation_id));
    expect(adoptBlueprintDraft).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(screen.queryByRole('button',{name:'核对结果'})).toBeNull());
  });
});

it('preserves overlong author text without sending or truncating', async () => {
  openBook();
  const field=await ready();
  const text='云'.repeat(20001);
  fireEvent.change(field,{target:{value:text}});
  expect(screen.getByText(/全书大纲.*20,000/)).toBeTruthy();
  expect(field.value).toBe(text);
  expect(btn('保存草稿').disabled).toBe(true);
  expect(saveBlueprintDraft).not.toHaveBeenCalled();
});

it('核对指定建议后仍可切换其他待审稿，先放下也保留选择器', async () => {
  const second={...suggestion,id:'p2',content:{...book,structure:'第二版晚饭'}};
  stage(suggestion,second);
  const load = vi.mocked(fetchPendingProposals).getMockImplementation()!;
  vi.mocked(fetchPendingProposals).mockImplementation(async (id, args) => {
    const result = await load(id,args);
    return result.kind==='ok' && args?.draftId
      ? {...result,proposals:result.proposals.filter(row => row.id === args.draftId)} : result;
  });
  openBook();
  await screen.findByRole('button',{name:'助手建议'});
  act(()=>useBlueprintStore.getState().requestReview(project,'book','p2'));
  expect((await screen.findByTestId('blueprint-suggestion-review')).textContent).toContain('第二版晚饭');
  const selector = await screen.findByLabelText('选择建议') as HTMLSelectElement;
  expect(selector.options.length).toBe(2);
  fireEvent.change(selector,{target:{value:'p1'}});
  expect((await screen.findByTestId('blueprint-suggestion-review')).textContent).toContain('揭开锅盖');
  click('先放下');
  click('助手建议');
  await screen.findByLabelText('选择建议');
  expect(adoptBlueprintDraft).not.toHaveBeenCalled();
});

it('opens the exact requested suggestion, hides a pending detail and does not replace it from a late read', async () => {
  const second={...suggestion,id:'p2',content:{...book,structure:'晚饭后她去散步。'}};
  stage(suggestion,second);
  useBlueprintStore.getState().requestReview(project,'book','p2');
  openBook();
  expect((await screen.findByTestId('blueprint-suggestion-review')).textContent).toContain('饭后她去散步');
  expect(fetchPendingProposals).toHaveBeenCalledWith(project,{scopeKey:'book',draftId:'p2'});
  let finish!: () => void;
  vi.mocked(fetchBlueprintDraft).mockImplementationOnce(() => new Promise(resolve => {
    finish=()=>resolve({kind:'ok',value:suggestion});
  }));
  act(()=>useBlueprintStore.getState().requestReview(project,'book','p1'));
  await waitFor(()=>expect(fetchBlueprintDraft).toHaveBeenCalledWith(project,'p1',expect.anything()));
  expect(screen.queryByTestId('blueprint-suggestion-review')).toBeNull();
  act(()=>useBlueprintStore.getState().requestReview(project,'book','p2'));
  expect((await screen.findByTestId('blueprint-suggestion-review')).textContent).toContain('饭后她去散步');
  await act(async()=>finish());
  expect(screen.getByTestId('blueprint-suggestion-review').textContent).not.toContain('揭开锅盖');
});

it('keeps rejection distinct from setting aside and requires confirmation',async()=>{
  stage(suggestion);
  vi.mocked(rejectBlueprintProposal).mockImplementation(async(project_id,draft_id,{operation_id})=>({
    kind:'ok',value:{project_id,draft_id,operation_id,scope_key:'book',status:'rejected',revision:4},
  }));
  openBook();
  fireEvent.click(await screen.findByRole('button',{name:'助手建议'}));
  fireEvent.click(await screen.findByRole('button',{name:'建议选项'}));
  click('驳回建议');
  expect(rejectBlueprintProposal).not.toHaveBeenCalled();
  click('确认驳回');
  await waitFor(()=>expect(rejectBlueprintProposal).toHaveBeenCalledTimes(1));
  expect(adoptBlueprintDraft).not.toHaveBeenCalled();
});

it('guards unread recovery from direct edits, then retries without losing the earlier draft',async()=>{
  await recoveryStore.save({
    kind:'blueprint',projectId:project,documentId:'blueprint:book:new',path:'',baseFingerprint:'now',
    draft:JSON.stringify({...book,structure:'要找回的原句'}),savedAt:new Date().toISOString(),
  });
  const load=vi.spyOn(recoveryStore,'load').mockRejectedValueOnce(new Error('storage busy'));
  try {
    openBook();
    await screen.findByText(/暂时无法读取本机草稿/);
    expect((screen.getByLabelText('自由原文') as HTMLTextAreaElement).disabled).toBe(true);
    click('重新读取本机草稿');
    await screen.findByDisplayValue('要找回的原句');
    expect((await ready()).value).toBe('要找回的原句');
  } finally {
    load.mockRestore();
  }
});

it('never claims a durable local write when storage is memory only',async()=>{
  openBook();
  fireEvent.change(await ready(),{target:{value:'临时的一句。'}});
  await screen.findByText('仅当前窗口保留');
  expect(screen.queryByText('本机已记下')).toBeNull();
});
