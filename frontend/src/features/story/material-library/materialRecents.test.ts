import { beforeEach, expect, it } from 'vitest';
import { useMaterialRecents } from './materialRecents';

beforeEach(() => useMaterialRecents.setState({ byProject: {} }));

it('最近查看按项目隔离、去重并限制条数，不接受别的项目资料', () => {
  const store = useMaterialRecents.getState();
  for (let index = 0; index < 10; index += 1) store.remember('alpha', { id: `a${index}`, project_id: 'alpha', name: `人物${index}`, kind: 'character' });
  store.remember('beta', { id: 'b', project_id: 'beta', name: '乙项目人物', kind: 'character' });
  store.remember('alpha', { id: 'b', project_id: 'beta', name: '不该出现', kind: 'character' });
  store.remember('alpha', { id: 'a7', project_id: 'alpha', name: '更新后的名字', kind: 'character' });
  const recent = useMaterialRecents.getState().byProject;
  expect(recent.alpha).toHaveLength(6);
  expect(recent.alpha[0]).toMatchObject({ id: 'a7', name: '更新后的名字' });
  expect(recent.alpha.filter((row) => row.id === 'a7')).toHaveLength(1);
  expect(recent.alpha.some((row) => row.project_id !== 'alpha')).toBe(false);
  store.remove('alpha', 'a7');
  expect(useMaterialRecents.getState().byProject.alpha.some((row) => row.id === 'a7')).toBe(false);
  store.clear('alpha');
  expect(useMaterialRecents.getState().byProject.alpha).toBeUndefined();
  expect(useMaterialRecents.getState().byProject.beta).toHaveLength(1);
});
