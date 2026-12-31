import { describe, expect, it } from 'vitest';
import type { AppConfig } from '../services/config';
import { displayName, workspaceStatus } from './workspace';

// Field names mirror GET /api/config as implemented in backend/main.py.
function config(overrides: Partial<AppConfig> = {}): AppConfig {
  return {
    name: 'Yanxu Story',
    version: '0.4.0',
    workspaceRoot: '/tmp/yanxu-test-vault',
    searchEnabled: true,
    demoMode: false,
    alreadyDonated: false,
    autosaveDelayMs: 1000,
    defaultTheme: 'storyide-dark',
    uploadMaxNoteMb: 10,
    sharePublicOrigin: '',
    story: { projectId: 'alpha', proposalsRequireReview: true, schemaVersion: 1 },
    authentication: { enabled: false },
    ...overrides,
  };
}

describe('workspaceStatus', () => {
  it('identifies the open project and where work is saved', () => {
    expect(workspaceStatus(config())).toEqual({
      label: '项目 alpha',
      detail: '文稿和故事资料将保存在这个项目中。',
    });
  });

  it('reports a missing project instead of implying writes are safe', () => {
    expect(workspaceStatus(config({ story: { ...config().story, projectId: '' } })).label).toBe(
      '尚未选择项目',
    );
  });

  it('surfaces demo mode in text, not only styling', () => {
    expect(workspaceStatus(config({ demoMode: true })).label).toBe('演示模式');
  });
});

describe('displayName', () => {
  it('falls back when the server sends a blank name', () => {
    expect(displayName(config({ name: '   ' }), 'Yanxu Story')).toBe('Yanxu Story');
  });

  it('keeps an author-configured name', () => {
    expect(displayName(config({ name: '我的小说台' }), 'Yanxu Story')).toBe('我的小说台');
  });
});
