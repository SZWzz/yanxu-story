import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { SimulationStageWorkspace } from './SimulationStageWorkspace';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const reply = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
const draft = () => screen.getByLabelText('导演干预指令') as HTMLInputElement;
const changeRoom = (value: string) => fireEvent.change(screen.getByLabelText('选择推演室'), { target: { value } });
const typeDraft = (value: string) => fireEvent.change(draft(), { target: { value } });

function setup(send: () => Promise<Response> = async () => reply({})) {
  const fetcher = vi.fn(async (input: string) => {
    const url = new URL(input, 'http://local');
    const path = url.pathname;
    const project_id = path.split('/')[3];
    const rooms = ['east', 'west'].map(group_id => ({
      project_id, group_id, title: project_id + '-' + group_id, room_mode: 'simulation',
      topology_kind: 'router', cast: [{ actor_id: 'host', role_kind: 'director', name: '引路人' }],
      status: 'active', group_status: 'active',
    }));
    if (path.endsWith('/simulations')) return reply({ project_id, rooms });
    if (path.endsWith('/agents')) return reply({ project_id, agents: [] });
    if (path.endsWith('/presets')) return reply({ project_id, presets: [] });
    if (path.endsWith('/entities')) return reply({ entities: [] });
    if (path.endsWith('/chapters')) return reply({ chapters: [] });
    if (path.endsWith('/interject')) return send();
    const group_id = path.split('/')[5];
    if (path.endsWith('/events')) return reply({ project_id, group_id, events: [
      { key: 'pub', revision: 1, visibility: 'public', value: { public_text: project_id + '公开' + group_id } },
      { key: 'priv', revision: 1, visibility: 'private', value: { monologue: '隐藏日记' + group_id } },
    ] });
    return reply(rooms.find(room => room.group_id === group_id));
  });
  vi.stubGlobal('fetch', fetcher);
  return render(<SimulationStageWorkspace projectId="one" />);
}

it('only shows private events with consent for the active room', async () => {
  setup();
  await screen.findByText('one公开east');
  expect(screen.queryByText('隐藏日记east')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: '更多' }));
  fireEvent.click(await screen.findByLabelText('显示私有/导演视角'));
  expect(await screen.findByText('隐藏日记east')).toBeTruthy();
  fireEvent.keyDown(document.activeElement ?? document, { key: 'Escape' });
  changeRoom('west');
  await screen.findByText('one公开west');
  expect(screen.queryByText('隐藏日记west')).toBeNull();
});

it('retains an unsent instruction for its own room only and isolates new projects', async () => {
  const view = setup();
  await screen.findByText('one公开east');
  typeDraft('东室的指令');
  fireEvent.click(screen.getByText('引路人'));
  changeRoom('west');
  await screen.findByText('one公开west');
  expect(draft().value).toBe('');
  expect(screen.queryByText(/视角概览/)).toBeNull();
  typeDraft('西室的指令');
  changeRoom('east');
  await screen.findByText('one公开east');
  expect(draft().value).toBe('东室的指令');
  view.rerender(<SimulationStageWorkspace projectId="two" />);
  await screen.findByText('two公开east');
  expect(draft().value).toBe('');
});

it('does not send while choosing an IME candidate or erase later edits on acknowledgement', async () => {
  let finish!: (response: Response) => void;
  const send = vi.fn(() => new Promise<Response>(resolve => { finish = resolve; }));
  setup(send);
  await screen.findByText('one公开east');
  typeDraft('按住灯芯');
  fireEvent.keyDown(draft(), { key: 'Enter', isComposing: true });
  expect(send).not.toHaveBeenCalled();
  fireEvent.keyDown(draft(), { key: 'Enter' });
  expect(send).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole('button', { name: '取消' })).toBeNull();
  typeDraft('等下一场雨');
  finish(reply({ instruction_id: 'i', message_id: 'm' }));
  await waitFor(() => expect(screen.getByRole('button', { name: '发送指令' }).hasAttribute('disabled')).toBe(false));
  expect(draft().value).toBe('等下一场雨');
});

it('reports a refused instruction separately from an unconfirmed response', async () => {
  setup(async () => reply({ detail: { message: '指令太长' } }, 422));
  await screen.findByText('one公开east');
  typeDraft('等待回声');
  fireEvent.keyDown(draft(), { key: 'Enter' });
  expect(await screen.findByText(/指令未发送/)).toBeTruthy();
  expect(draft().value).toBe('等待回声');
});

it.each([200, 503])('keeps the instruction when no receipt is confirmed (%s)', async status => {
  setup(async () => reply({}, status));
  await screen.findByText('one公开east');
  typeDraft('先藏起信');
  fireEvent.keyDown(draft(), { key: 'Enter' });
  expect(await screen.findByText(/指令.*未确认/)).toBeTruthy();
  expect(draft().value).toBe('先藏起信');
});
