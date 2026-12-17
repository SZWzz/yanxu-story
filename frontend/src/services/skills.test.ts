import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  applySettingsSkillManage,
  fetchSettingsSkills,
  previewSettingsSkillManage,
  viewSettingsSkill,
} from './skills';

function respond(status = 200, body: unknown = {}) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => new Response(JSON.stringify(body), {
      status,
      headers: { 'content-type': 'application/json' },
    })),
  );
}

const FINGERPRINT = 'a'.repeat(64);

const CATALOG = {
  project_id: 'alpha',
  skills: [{
    name: 'story-review',
    description: 'Review a chapter.',
    path: '.storyide/skills/story-review',
    source: 'project',
    fingerprint: FINGERPRINT,
  }],
  skipped: [],
  count: 1,
  audit: { stale: [], stale_after_days: 90, count: 1 },
  fingerprint: 'b'.repeat(64),
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('settings skill client', () => {
  it('reads the settings catalog from the project-scoped route', async () => {
    respond(200, CATALOG);

    await expect(fetchSettingsSkills('alpha')).resolves.toEqual({ kind: 'ok', catalog: CATALOG });
    expect(fetch).toHaveBeenCalledWith(
      '/api/agent/skills?project_id=alpha',
      expect.objectContaining({ method: 'GET', credentials: 'same-origin' }),
    );
  });

  it('views a skill and previews/applies a manage payload', async () => {
    respond(200, {
      project_id: 'alpha',
      name: 'story-review',
      description: 'Review a chapter.',
      path: 'SKILL.md',
      skill_path: '.storyide/skills/story-review',
      source: 'project',
      fingerprint: FINGERPRINT,
      content: '---\nname: story-review\n---\n',
      kind: 'skill',
    });
    await expect(viewSettingsSkill('alpha', 'story-review')).resolves.toMatchObject({ kind: 'ok' });
    expect(fetch).toHaveBeenCalledWith(
      '/api/agent/skills/story-review/view?project_id=alpha',
      expect.objectContaining({ method: 'POST' }),
    );

    const preview = {
      project_id: 'alpha',
      operation: 'manage_skill',
      summary: 'create Skill new-skill',
      target: '.storyide/skills/new-skill/SKILL.md',
      skill_name: 'new-skill',
      action: 'create',
      risk: 'high',
      before_hash: null,
      after_hash: FINGERPRINT,
      diff: '+new-skill',
      reason: '',
      reversible: true,
    };
    respond(200, preview);
    await expect(previewSettingsSkillManage('alpha', {
      action: 'create',
      name: 'new-skill',
      content: '---\nname: new-skill\n---\n',
    })).resolves.toEqual({ kind: 'ok', preview });
    expect(fetch).toHaveBeenCalledWith(
      '/api/agent/skills/manage/preview?project_id=alpha',
      expect.objectContaining({ method: 'POST' }),
    );

    respond(200, { ...preview, status: 'applied' });
    await expect(applySettingsSkillManage('alpha', {
      action: 'create',
      name: 'new-skill',
      content: '---\nname: new-skill\n---\n',
    })).resolves.toMatchObject({ kind: 'ok', result: { status: 'applied' } });
    expect(fetch).toHaveBeenCalledWith(
      '/api/agent/skills/manage/apply?project_id=alpha',
      expect.objectContaining({ method: 'POST' }),
    );
  });

  it('maps auth and server failures to explicit states', async () => {
    respond(401, { detail: 'Not authenticated' });
    await expect(fetchSettingsSkills('alpha')).resolves.toEqual({ kind: 'unauthorized' });

    respond(400, { detail: { code: 'skill_error', message: 'skill name must be lowercase kebab-case' } });
    await expect(fetchSettingsSkills('alpha')).resolves.toEqual({
      kind: 'failed',
      detail: 'skill name must be lowercase kebab-case',
    });
  });
});
