import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AgentSkillsSubPage } from './AgentExtensionsSubPages';

afterEach(() => {
  vi.unstubAllGlobals();
});

function row(name: string) {
  return { name, description: '核对本章', source: 'builtin', enabled: true, installed_private: false };
}

const defaultSkills = [row('expert-character'), row('expert-reader'), row('expert-style'), row('story-review')];

async function openSkills({
  agent = 'winter', pins = [] as string[], skills = defaultSkills, reject = false,
} = {}) {
  const path = `/api/projects/book/simulations/agents/${agent}/extensions`;
  const onNotice = vi.fn();
  const puts: Record<string, string[]>[] = [];
  const value = {
    project_id: 'book', agent_id: agent, is_default: agent === 'default',
    skills_mode: 'all', enabled_skills: [] as string[], disabled_skills: [] as string[],
    expert_skills: pins, skills, private_skills: [],
  };
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    if (String(input) !== path) return new Response('unexpected request', { status: 404 });
    if (init?.method === 'PUT') {
      const patch = JSON.parse(String(init.body));
      puts.push(patch);
      if (reject) return Response.json({ detail: { code: 'invalid_extensions', message: '该方法目前不可用' } }, { status: 422 });
      Object.assign(value, patch);
      value.skills = skills.map((skill) => ({
        ...skill,
        enabled: value.skills_mode === 'all'
          ? !value.disabled_skills.includes(skill.name)
          : value.enabled_skills.includes(skill.name),
      }));
      value.expert_skills = value.expert_skills.filter((id) => value.skills.some((s) => s.name === id && s.enabled));
    }
    return Response.json(value);
  }));
  render(<AgentSkillsSubPage projectId="book" agentId={agent} agentLabel="晚风" onNotice={onNotice} />);
  await screen.findByRole('searchbox', { name: '搜索技能' });
  return { puts, onNotice };
}

function button(name: string) {
  return screen.getByRole<HTMLButtonElement>('button', { name });
}

describe('自定义助手复用内置专家技能', () => {
  it('去 AI 味与文风一致性可分别检索、一起固定，关闭其中一个不影响另一个', async () => {
    const { puts } = await openSkills({ skills: [
      row('expert-deai'), row('expert-style-consistency'), row('expert-style'),
    ] });
    const search = screen.getByRole('searchbox', { name: '搜索技能' });
    for (const value of ['去ai味', '去 AI 味', '去 aI味专家']) {
      fireEvent.change(search, { target: { value } });
      expect(screen.getByText('去 AI 味专家')).toBeTruthy();
      expect(screen.queryByText('文风一致性检查专家')).toBeNull();
    }
    fireEvent.click(button('固定 去 AI 味专家'));
    await screen.findByRole('button', { name: '取消固定 去 AI 味专家' });
    fireEvent.change(search, { target: { value: '文风一致性' } });
    expect(screen.queryByText('文学编辑')).toBeNull();
    fireEvent.click(button('固定 文风一致性检查专家'));
    await screen.findByRole('button', { name: '取消固定 文风一致性检查专家' });
    expect(puts[1]).toEqual({ expert_skills: ['expert-deai', 'expert-style-consistency'] });
    fireEvent.change(search, { target: { value: '' } });
    fireEvent.click(screen.getByLabelText('启用技能 去 AI 味专家'));
    await waitFor(() => expect(button('固定 去 AI 味专家').disabled).toBe(true));
    expect(puts[2]).toEqual({ skills_mode: 'all', disabled_skills: ['expert-deai'] });
    expect(button('取消固定 文风一致性检查专家').getAttribute('aria-pressed')).toBe('true');
  });

  it('按中文名筛选，只给当前助手固定内置方法，取消后技能仍启用', async () => {
    const { puts } = await openSkills({ pins: ['expert-style'] });
    const search = screen.getByRole('searchbox', { name: '搜索技能' });
    fireEvent.change(search, { target: { value: '人物心理' } });
    expect(screen.getByText('人物心理专家')).toBeTruthy();
    expect(screen.queryByText('文学编辑')).toBeNull();
    expect(puts).toEqual([]);
    fireEvent.click(button('固定 人物心理专家'));
    await waitFor(() => expect(button('取消固定 人物心理专家').getAttribute('aria-pressed')).toBe('true'));
    expect(puts).toEqual([{ expert_skills: ['expert-style', 'expert-character'] }]);
    fireEvent.change(search, { target: { value: 'expert-' } });
    expect(button('固定 读者体验专家').disabled).toBe(true);
    expect(screen.getByText(/最多固定两种/)).toBeTruthy();
    fireEvent.click(button('取消固定 人物心理专家'));
    await waitFor(() => expect(button('固定 读者体验专家').disabled).toBe(false));
    expect(puts[1]).toEqual({ expert_skills: ['expert-style'] });
    expect(screen.getByRole<HTMLInputElement>('checkbox', { name: '启用技能 人物心理专家' }).checked).toBe(true);
    expect(screen.getByText(/盲读请.*内置/)).toBeTruthy();
  });

  it('关闭后按服务端结果移除固定，重新开启不自动固定', async () => {
    const { puts } = await openSkills({ pins: ['expert-character'] });
    const checkbox = screen.getByRole<HTMLInputElement>('checkbox', { name: '启用技能 人物心理专家' });
    fireEvent.click(checkbox);
    await waitFor(() => expect(button('固定 人物心理专家').disabled).toBe(true));
    expect(puts[0]).toEqual({ skills_mode: 'all', disabled_skills: ['expert-character'] });
    fireEvent.click(checkbox);
    await waitFor(() => expect(button('固定 人物心理专家').disabled).toBe(false));
    fireEvent.click(button('固定 人物心理专家'));
    await screen.findByRole('button', { name: '取消固定 人物心理专家' });
    fireEvent.click(button('全部关闭'));
    await waitFor(() => expect(button('固定 人物心理专家').disabled).toBe(true));
    expect(puts.at(-1)).toEqual({ skills_mode: 'selected', enabled_skills: [] });
  });

  it('普通技能、项目同名技能与已有专属副本不能充当内置专家方法', async () => {
    await openSkills({ skills: [
      { ...row('expert-character'), source: 'project' },
      { ...row('expert-deai'), source: 'project' },
      { ...row('expert-style-consistency'), source: 'plugin' },
      { ...row('expert-reader'), installed_private: true },
      row('expert-unknown'), row('story-review'), row('expert-world'),
    ] });
    expect(screen.getAllByRole('button', { name: /^固定 / })).toEqual([button('固定 世界观顾问')]);
    expect(screen.queryByText('人物心理专家')).toBeNull();
    expect(screen.queryByText('去 AI 味专家')).toBeNull();
    expect(screen.queryByText('文风一致性检查专家')).toBeNull();
  });

  it('默认主执笔保留原技能开关', async () => {
    await openSkills({ agent: 'default' });
    expect(screen.getByLabelText('启用技能 人物心理专家')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /^固定 / })).toBeNull();
  });

  it('保存失败不把新方法标为已固定', async () => {
    const { onNotice } = await openSkills({ reject: true });
    fireEvent.click(button('固定 读者体验专家'));
    await waitFor(() => expect(onNotice).toHaveBeenCalledWith('保存失败：该方法目前不可用'));
    expect(button('固定 读者体验专家').getAttribute('aria-pressed')).toBe('false');
  });

  it('切换项目后不套用上一位助手迟到的固定结果或成功提示', async () => {
    let finish!: (response: Response) => void;
    const result = new Promise<Response>((resolve) => { finish = resolve; });
    const notice = vi.fn();
    const first = { project_id: 'first', agent_id: 'winter', is_default: false, skills: [row('expert-character')], expert_skills: [] };
    const second = { ...first, project_id: 'second', skills: [row('expert-style')] };
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (init?.method === 'PUT') return result;
      return Response.json(String(input).includes('/first/') ? first : second);
    }));
    const view = (projectId: string) =>
      <AgentSkillsSubPage projectId={projectId} agentId="winter" agentLabel="晚风" onNotice={notice} />;
    const page = render(view('first'));
    fireEvent.click(await screen.findByRole('button', { name: '固定 人物心理专家' }));
    page.rerender(view('second'));
    await screen.findByText('文学编辑');
    await act(async () => { finish(Response.json({ ...first, expert_skills: ['expert-character'] })); });
    expect(screen.queryByText('人物心理专家')).toBeNull();
    expect(button('固定 文学编辑').disabled).toBe(false);
    expect(notice).not.toHaveBeenCalled();
  });
});
