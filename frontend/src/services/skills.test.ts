import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  applyInstallSettingsSkill,
  applySettingsSkillManage,
  fetchSettingsSkills,
  previewInstallSettingsSkill,
  previewSettingsSkillManage,
  uploadSettingsSkillArchive,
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

  it('sends manage classification and routing cues through preview and apply', async () => {
    const classification = {
      category: 'story-review',
      category_description: '审阅与校对',
      when_to_use: ['检查正文', '核对事实'],
      avoid_when: ['改写正文'],
    };
    const payload = {
      action: 'update' as const,
      name: 'story-review',
      content: '---\nname: story-review\ndescription: 审阅\n---\n',
      expected_hash: FINGERPRINT,
      category: 'story-review',
      category_description: '审阅与校对',
      when_to_use: ['检查正文', '核对事实'],
      avoid_when: ['改写正文'],
    };
    const preview = {
      project_id: 'alpha',
      operation: 'manage_skill',
      summary: 'update Skill story-review',
      target: '.storyide/skills/story-review/SKILL.md',
      skill_name: 'story-review',
      action: 'update',
      risk: 'high',
      before_hash: FINGERPRINT,
      after_hash: 'c'.repeat(64),
      diff: '-old\n+new\n',
      reason: '',
      reversible: true,
      classification,
    };
    respond(200, preview);
    await expect(previewSettingsSkillManage('alpha', payload)).resolves.toEqual({
      kind: 'ok',
      preview,
    });
    expect(vi.mocked(fetch)).toHaveBeenLastCalledWith(
      '/api/agent/skills/manage/preview?project_id=alpha',
      expect.objectContaining({
        method: 'POST',
        credentials: 'same-origin',
        body: JSON.stringify(payload),
      }),
    );

    respond(200, { ...preview, status: 'applied' });
    await expect(applySettingsSkillManage('alpha', payload)).resolves.toMatchObject({
      kind: 'ok',
      result: { status: 'applied', classification },
    });
    expect(vi.mocked(fetch)).toHaveBeenLastCalledWith(
      '/api/agent/skills/manage/apply?project_id=alpha',
      expect.objectContaining({
        method: 'POST',
        credentials: 'same-origin',
        body: JSON.stringify(payload),
      }),
    );
  });
});


describe('settings skill install client', () => {
  it('uploads a ZIP and sends preview/apply install payloads', async () => {
    const upload = {
      project_id: 'alpha',
      archive_id: 'a'.repeat(32),
      filename: 'demo-skill.zip',
      sha256: 'c'.repeat(64),
      size_bytes: 42,
    };
    respond(200, upload);
    const fetchMock = vi.mocked(fetch);
    // jsdom's File has no bytes; the helper validates name and size only.
    const file = { name: 'demo-skill.zip', size: 42 } as File;
    await expect(uploadSettingsSkillArchive('alpha', file)).resolves.toEqual({
      kind: 'ok',
      attachment: upload,
    });
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/agent/skills/install/archive?project_id=alpha',
      expect.objectContaining({ method: 'POST', credentials: 'same-origin' }),
    );

    const preview = {
      project_id: 'alpha',
      operation: 'install_attached_skill_archive',
      summary: '安装 Skill demo-skill',
      target: '.storyide/skills/demo-skill',
      skill_name: 'demo-skill',
      description: 'Demo skill.',
      classification: {
        category: 'story-review',
        category_description: '审阅',
        when_to_use: ['检查正文'],
        avoid_when: [],
      },
      archive_id: upload.archive_id,
      archive_hash: upload.sha256,
      file_count: 1,
      files: [{ path: 'SKILL.md', size_bytes: 42, sha256: upload.sha256 }],
      risk: 'high',
      before_hash: null,
      after_hash: upload.sha256,
      diff: '+SKILL.md',
      reversible: true,
      action: 'install',
      reason: '',
    };
    const payload = {
      archive_id: upload.archive_id,
      sha256: upload.sha256,
      category: 'story-review',
      when_to_use: ['检查正文'],
    };
    respond(200, preview);
    await expect(previewInstallSettingsSkill('alpha', payload)).resolves.toEqual({ kind: 'ok', preview });
    expect(vi.mocked(fetch)).toHaveBeenCalledWith(
      '/api/agent/skills/install/preview?project_id=alpha',
      expect.objectContaining({ method: 'POST' }),
    );

    respond(200, { ...preview, status: 'installed' });
    await expect(applyInstallSettingsSkill('alpha', payload)).resolves.toMatchObject({
      kind: 'ok',
      result: { status: 'installed' },
    });
    expect(vi.mocked(fetch)).toHaveBeenCalledWith(
      '/api/agent/skills/install/apply?project_id=alpha',
      expect.objectContaining({ method: 'POST' }),
    );
  });

  it('rejects a mismatched upload response and preserves server errors', async () => {
    respond(200, {
      project_id: 'beta',
      archive_id: 'a'.repeat(32),
      filename: 'demo-skill.zip',
      sha256: 'c'.repeat(64),
      size_bytes: 42,
    });
    const file = { name: 'demo-skill.zip', size: 42 } as File;
    await expect(uploadSettingsSkillArchive('alpha', file)).resolves.toEqual({
      kind: 'failed',
      detail: 'Skill 压缩包上传响应无效',
    });

    respond(400, { detail: 'Skill 压缩包是空的' });
    await expect(uploadSettingsSkillArchive('alpha', file)).resolves.toEqual({
      kind: 'failed',
      detail: 'Skill 压缩包是空的',
    });
  });
});
