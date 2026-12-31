import { expect, it } from 'vitest';
import { branchScenes, fromBlueprint, toSceneBeats, layoutPositions } from './projection';
import { routeScenes } from './editor';
import { reviewText } from './reviewText';
import { writeStorageJson } from '../../lib/storage';

it('批注不改引文、书名、英文句子和场景原名，场次由真实路线决定', () => {
  const scenes = [{ id: 'n10', title: '「别回头」' }, { id: 'n1', title: '节点上的人' }];
  expect(reviewText('n10 里说「跟着节拍走」，n1 才开口。', scenes))
    .toBe('「别回头」里说「跟着节拍走」，「节点上的人」才开口。');
  expect(reviewText('她拿起《行动的节拍》，念道“action，n10”。', scenes))
    .toBe('她拿起《行动的节拍》，念道“action，n10”。');
  expect(reviewText('Show the action before revealing the goal.')).toBe('Show the action before revealing the goal.');
});

it('没有场景表的旧记录不会把内部编号当成场次，也不露出截断的长编号', () => {
  const text = reviewText('position=3 的节点（a134ca80…）没有 action，n10 的时间不明。');
  expect(text).toContain('第 3 场');
  expect(text).not.toMatch(/a134ca80|action|n10|第 10 场/);
});

it('蓝图映射保留来源 ID，排序回写只取选用路线，拒绝静默截断', () => {
  const source = fromBlueprint({
    outline: [{ id: 'A', text: '出发' }],
    scene_beats: [{ id: 'B', title: '提灯', beat_kind: 'opening', subtext: '黑夜' }],
  });
  expect(routeScenes(source)[0]).toMatchObject({ title: '提灯', source_beat_id: 'B', kind: 'opening' });
  expect(toSceneBeats(source)).toMatchObject([{ id: 'B', title: '提灯' }]);
  expect(() => toSceneBeats(fromBlueprint({
    outline: Array.from({ length: 17 }, (_, i) => ({ id: String(i), text: '节拍' })),
  }))).toThrow('16');
});
it('只有走向也能先写成一场，不按段落强拆，不覆盖已经安排好的场景', () => {
  const direction = '父亲收碗时她又要了一碗饭。\n\n她碗里的饭明明还没动。';
  const graph = fromBlueprint({ title: '晚饭', direction, outline: [] });
  expect(routeScenes(graph)).toMatchObject([{ title: '晚饭', action: direction }]);
  expect(toSceneBeats(graph)).toMatchObject([{ action: direction, beat_kind: 'scene' }]);
  expect(routeScenes(fromBlueprint({ direction, outline: [{ id: 'b', text: '吃饭' }] })))
    .toMatchObject([{ title: '吃饭' }]);
  expect(fromBlueprint({ direction: '  ', outline: [] }).nodes).toEqual([]);
});

it('长走向留在蓝图来源，不静默截断或塞进超限的场景字段', () => {
  const long = '饭'.repeat(4097);
  const graph = fromBlueprint({ title: '晚饭', direction: long, outline: [] });
  expect(routeScenes(graph)).toMatchObject([{ title: '晚饭' }]);
  expect(graph.nodes[0].action).toBeUndefined();
  expect(graph.nodes[0].notes).toContain('蓝图来源');
});

it('往返保留自定义类型和动作、结果、情绪，原有钩子和人物不会被擦掉', () => {
  const scene = {
    id: 'dinner', beat_kind: '余韵', title: '饭后', action: '父亲坐了下来。', outcome: '女儿把包挂上椅背。',
    emotion: '松了口气', subtext: '不着急了', hook_label: '别着急说开', active_entity_id: 'father',
  };
  const graph = fromBlueprint({ scene_beats: [scene], outline: [] });
  expect(routeScenes(graph)).toMatchObject([{
    kind: '余韵', action: scene.action, outcome: scene.outcome, emotion: scene.emotion, actor_ids: ['father'],
  }]);
  expect(toSceneBeats(graph, [scene])).toEqual([scene]);
  graph.nodes[0].emotion = '';
  graph.nodes[0].kind = '';
  expect(toSceneBeats(graph, [scene])[0]).toMatchObject({ beat_kind: 'scene', emotion: '' });
});

it('推演完整预览每一场，不将只有梗概的旧分支伪造成单场路线', () => {
  const beats = [
    { id: 'a', title: '出发', beat_kind: 'scene', action: '动身', subtext: '他们等不起了', active_entity_id: 'father' },
    { id: 'b', title: '落雨', beat_kind: '转折', subtext: '', emotion: '着急', outcome: '回去' },
  ];
  const scenes = branchScenes({ id: 'x', suggested_beats: beats });
  expect(scenes).toMatchObject([
    { title: '出发', action: '动身', subtext: '他们等不起了', actor_ids: ['father'] },
    { title: '落雨', kind: '转折', emotion: '着急', outcome: '回去' },
  ]);
  expect(scenes[0].id).not.toBe(branchScenes({ id: 'y', suggested_beats: beats })[0].id);
  expect(branchScenes({ id: 'legacy' })).toEqual([]);
});
it('布局坐标不写入剧情，忽略错误的本地数据', () => {
  writeStorageJson('positions', { a: { x: 3, y: 5 }, b: { x: 2 }, c: { x: 10, y: 7, label: '不应回写' } });
  expect(layoutPositions('positions')).toEqual({ a: { x: 3, y: 5 }, c: { x: 10, y: 7 } });
  expect(layoutPositions('other')).toEqual({});
});
