import { spawnSync } from 'node:child_process';
import { basename, join } from 'node:path';
import { expect, test, type Page } from '@playwright/test';

import { startIsolatedBackend, type IsolatedBackend } from './isolatedBackend';
import { backendPython } from './pythonCommand';

let backend: IsolatedBackend;
let project: string;
let chapter: string;
let proposal: string;
const title = '关门前的一碗饭';
const manuscript = '她把包挂在椅背。';
const chosen = '饭还热着。你坐。';
const unseen = '这句话留给另一种结局。';
const suggested = '父亲把空碗挪到她手边。';

// Seed only invented dialogue in the isolated store. The room, transcript,
// grants, staged suggestion, adoption status and chapter use the real backend.
function addScenes(theatre: string, group: string) {
  expect(basename(backend.vault)).toMatch(/^storyide-isolated-/);
  const repo = join(process.cwd(), '..');
  const script = `
import asyncio, sys
from pathlib import Path
from backend.agent_simulations import SimulationStore
from backend.group_chat_proposals import stage_group_chat_proposals
from backend.story_state import StoryStateStore
from yanxu_harness.context.compartments import VisibilityScope
vault, project, chapter, stage, group, selected, other, change = sys.argv[1:]
story = StoryStateStore(vault, project_id=project)
sim = SimulationStore(Path(vault)/".storyide"/"simulations.sqlite3")
scope = "chapter:" + chapter
current = story.blueprint_service().current(scope)
receipts = stage_group_chat_proposals(
    project_id=project, group_id=group, run_id="review-one", round_index=0, actor_id="lead",
    actor_name="主笔", effective_tools=["propose_blueprint_changes"], story_store=story,
    raw_proposals=[{"type":"blueprint_proposal","scope_key":scope,"content":current["content"] | {"direction":change}}])
assert receipts[0]["status"] == "staged", receipts
async def seed():
    for i, (room, text) in enumerate([(stage,selected),(stage,other),(group,"有个新想法。")]):
        value = {"name":"主笔","role_kind":"analyst","actor_id":"lead","public_text":text,"round_index":i}
        if room == group:
            value.update(event_type="actor_message",run_id="review-one",staged_proposals=receipts)
        await sim.blackboard.put(f"turn:{i}:lead", value, namespace=project, group_id=room,
                                 author_actor_id="lead", visibility=VisibilityScope.PUBLIC)
asyncio.run(seed())
sim.close()
print(receipts[0]["proposal_id"])
`;
  const result = spawnSync(backendPython(repo),
    ['-c', script, backend.vault, project, chapter, theatre, group, chosen, unseen, suggested],
    { cwd: repo, encoding: 'utf-8', env: { ...process.env, NOTES_DIR: backend.vault, PYTHONIOENCODING:'utf-8' } });
  expect(result.status, result.stderr).toBe(0);
  return result.stdout.trim();
}

test.beforeAll(async () => {
  backend = await startIsolatedBackend(4347);
  project = (await (await backend.api.get('/api/config')).json()).story.projectId;
  const created = await backend.api.post('/api/story/chapters?project_id=' + project, { data:{
    title, note_path:'章节/晚饭.md', content:manuscript, status:'drafting',
  } });
  expect(created.ok()).toBe(true);
  chapter = (await created.json()).id;
  const room = async (room_mode: 'simulation' | 'group_chat', name: string) => {
    const result = await backend.api.post('/api/projects/' + project + '/simulations', { data: {
      title:name, room_mode, chapter_id:chapter, cast:[
        {actor_id:'director',role_kind:'director',name:'导演'},
        {actor_id:'lead',role_kind:'analyst',name:'主笔'},
      ],
    }});
    expect(result.ok(), await result.text()).toBe(true);
    return (await result.json()).group_id;
  };
  proposal = addScenes(await room('simulation','重逢演绎'), await room('group_chat','晚饭讨论'));
});
test.afterAll(async () => { await backend?.stop(); });

async function enter(page: Page, width: number) {
  await page.setViewportSize({width,height:width < 600 ? 844 : 980});
  await page.goto(backend.origin);
  await expect(page.getByTestId('workspace-status')).toBeVisible();
  const writes: string[] = [];
  page.on('request', request => {
    const url = new URL(request.url());
    if (request.method() !== 'GET' && /\/(?:story\/(?:blueprints|chapters|plot)|agent\/sessions|simulations|notes)(?:\/|$)/.test(url.pathname)) {
      writes.push(request.method() + ' ' + url.pathname);
    }
  });
  return writes;
}

async function unchanged(page: Page, writes: string[]) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  const desc = await (await backend.api.get('/api/story/chapters/' + chapter + '?project_id=' + project)).json();
  expect(desc.content).toBe(manuscript);
  const current = await (await backend.api.get('/api/story/blueprints/current?scope_key=chapter:' + chapter + '&project_id=' + project)).json();
  expect(current.content.direction).toBe('');
  const pending = await (await backend.api.get('/api/story/blueprints/proposals?project_id=' + project)).json();
  expect(pending.items.map((row: {id:string})=>row.id)).toEqual([proposal]);
  expect(writes).toEqual([]);
}

for (const width of [1440,390]) {
  test('剧场只带回选中的假设，不自动推演或写入 ' + width, async ({ page },info) => {
    const writes = await enter(page,width);
    await page.getByRole('button',{name:'推演剧场',exact:true}).first().click();
    const stage = page.getByRole('region',{name:'推演剧场'});
    const bring = stage.getByRole('button',{name:'作为备选带回'});
    await expect(bring).toBeDisabled();
    await stage.getByRole('checkbox',{name:/选入备选.*饭还热着/}).check();
    await expect(stage.getByRole('checkbox',{name:/选入备选.*另一种结局/})).not.toBeChecked();
    await bring.click();
    await expect(page.getByRole('textbox',{name:'你想试试哪种变化？'})).toHaveValue('来自剧场的假设 · 重逢演绎\n主笔：' + chosen);
    await expect(page.getByText(/未识别的当前值/)).toHaveCount(0);
    if (width < 768) await expect(page.getByRole('button', {name:/选择蓝图/})).toContainText(title);
    await expect(page.getByText('正在读取蓝图…')).toHaveCount(0);
    await page.screenshot({path:info.outputPath('stage-choice-' + width + '.png')});
    await unchanged(page,writes);
  });

  test('从当前文稿进入本章起草与审稿，保持既有文字 ' + width,async ({page})=>{
    const writes = await enter(page,width);
    await page.getByRole('button',{name:'蓝图',exact:true}).first().click();
    const workspace = page.getByTestId('blueprint-workspace');
    await expect(workspace).toBeVisible();
    const directory = workspace.getByRole('region',{name:'章节目录'});
    if (!await directory.isVisible()) await workspace.getByRole('button',{name:'章节目录'}).click();
    await directory.getByRole('button',{name:title,exact:true}).click();
    await page.getByRole('button',{name:'打开正文',exact:true}).click();
    await page.getByRole('button',{name:'文稿更多选项'}).click();
    await page.getByRole('button',{name:'起草与审稿',exact:true}).click();
    await expect(page.getByTestId('chapter-workflow-workspace')).toBeVisible();
    await unchanged(page,writes);
  });
  test('群聊暂存的蓝图建议直接定位到对应章节，先放下保留提案 ' + width,async({page})=>{
    const writes = await enter(page,width);
    if (width < 600) await page.getByRole('button',{name:'展开任务侧栏'}).first().click();
    await page.getByTestId('conversation-panel').getByRole('button',{name:/晚饭讨论/}).click();
    await page.getByRole('button',{name:'查看蓝图提案'}).click();
    const review = page.getByTestId('blueprint-suggestion-review');
    await expect(review).toContainText(suggested);
    await expect(page.getByTestId('blueprint-editor')).toContainText(title);
    await review.getByRole('button',{name:'先放下'}).click();
    await expect(review).toBeHidden();
    await unchanged(page,writes);
  });
}

test('从蓝图历史带回旧版为独立手稿，明确再次采用前当前版和历史均不变',async({page})=>{
  const base = '/api/story/blueprints';
  const read = async () => (await backend.api.get(base + '/current?scope_key=book&project_id=' + project)).json();
  const list = async () => (await backend.api.get(base + '/history?scope_key=book&project_id=' + project)).json();
  for (const [i,structure] of ['雨夜，她回到旧巷。','天亮后，她去了码头。'].entries()) {
    const current = await read();
    const draftResponse = await backend.api.post(base + '/drafts?project_id=' + project, {data:{
      scope_key:'book',content:{...current.content,structure},operation_id:'old-book-' + i,
      base_content_hash:current.content_hash,base_adopted_revision_id:current.adopted_revision_id,
      base_book_revision_id:current.target_ref.book_revision_id,
    }});
    expect(draftResponse.ok()).toBeTruthy();
    const draft = await draftResponse.json();
    const result = await backend.api.post(base + '/adopt?project_id=' + project,{data:{
      draft_id:draft.draft_id,expected_draft_revision:draft.revision,operation_id:'adopt-book-' + i,
      expected_current_hash:current.content_hash,expected_adopted_revision_id:current.adopted_revision_id,
    }});
    expect(result.ok()).toBeTruthy();
  }
  const history = await list();
  const current = await read();
  const writes = await enter(page,1440);
  await page.getByRole('button',{name:'蓝图',exact:true}).first().click();
  const editor = page.getByTestId('blueprint-editor');
  await expect(editor.getByRole('textbox',{name:'大纲原文'})).toHaveValue(current.content.structure);
  await editor.getByRole('button',{name:'更多',exact:true}).click();
  await editor.getByRole('button',{name:'历史',exact:true}).click();
  const revisions = page.getByTestId('version-blueprint-revisions');
  await revisions.getByRole('option').nth(1).click();
  await page.getByRole('button',{name:'从这版另起草稿'}).click();
  await page.getByRole('button',{name:'复制到手稿'}).click();
  await expect(editor.getByRole('textbox',{name:'大纲原文'})).toHaveValue('雨夜，她回到旧巷。');
  await editor.getByRole('button',{name:'核对并采用'}).click();
  const review = page.getByTestId('blueprint-manual-review');
  await expect(review).toContainText(current.content.structure);
  await expect(review).toContainText('雨夜，她回到旧巷。');
  await review.getByRole('button',{name:'返回修改'}).click();
  expect((await read()).adopted_revision_id).toBe(current.adopted_revision_id);
  expect((await list()).items).toEqual(history.items);
  expect(writes).toEqual([]);
});
