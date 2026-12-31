import { beforeEach, describe, expect, it } from 'vitest';

import { useChapterReadVersions } from './chapterReadVersions';

const chapter = { projectId: 'alpha', chapterId: 'chapter_1' };
const sameIdOtherProject = { projectId: 'beta', chapterId: 'chapter_1' };
const otherChapter = { projectId: 'alpha', chapterId: 'chapter_2' };

describe('chapter read version epochs', () => {
  beforeEach(() => {
    useChapterReadVersions.getState().reset();
  });

  it('starts at zero and only moves the chapter that was invalidated', () => {
    expect(useChapterReadVersions.getState().epochFor(chapter)).toBe(0);

    useChapterReadVersions.getState().invalidate(chapter);

    expect(useChapterReadVersions.getState().epochFor(chapter)).toBe(1);
    expect(useChapterReadVersions.getState().epochFor(otherChapter)).toBe(0);
  });

  it('does not leak an invalidation across projects that share a chapter id', () => {
    useChapterReadVersions.getState().invalidate(chapter);
    useChapterReadVersions.getState().invalidate(chapter);

    expect(useChapterReadVersions.getState().epochFor(chapter)).toBe(2);
    expect(useChapterReadVersions.getState().epochFor(sameIdOtherProject)).toBe(0);
  });

  it('answers zero for a missing identity instead of throwing', () => {
    expect(useChapterReadVersions.getState().epochFor(null)).toBe(0);
    expect(useChapterReadVersions.getState().epochFor(undefined)).toBe(0);
  });

  it('resolves a chapter by document path once the chapter list registered it', () => {
    useChapterReadVersions.getState().registerChapterPaths('alpha', [
      { chapterId: 'chapter_1', path: '章节/1.md' },
    ]);

    expect(useChapterReadVersions.getState().invalidateByPath('alpha', '章节/1.md')).toBe(true);
    expect(useChapterReadVersions.getState().epochFor(chapter)).toBe(1);
    expect(useChapterReadVersions.getState().epochFor(otherChapter)).toBe(0);
  });

  it('章节移动后登记新路径，旧路径不再触发旧章重读，其他项目不受影响', () => {
    const versions = useChapterReadVersions.getState();
    const old = {chapterId:'chapter_1', path:'正文/旧路径.md'};
    versions.registerChapterPaths('alpha', [old]);
    versions.registerChapterPaths('beta', [old]);
    versions.registerChapterPaths('alpha', [{...old, path:'新卷/新路径.md'}]);
    expect(versions.invalidateByPath('alpha', old.path)).toBe(false);
    expect(versions.invalidateByPath('alpha', '新卷/新路径.md')).toBe(true);
    expect(versions.invalidateByPath('beta', old.path)).toBe(true);
  });

  it('is an explicit no-op for an unregistered path or another project', () => {
    useChapterReadVersions.getState().registerChapterPaths('alpha', [
      { chapterId: 'chapter_1', path: '章节/1.md' },
    ]);

    expect(useChapterReadVersions.getState().invalidateByPath('alpha', '章节/2.md')).toBe(false);
    expect(useChapterReadVersions.getState().invalidateByPath('beta', '章节/1.md')).toBe(false);
    expect(useChapterReadVersions.getState().epochFor(chapter)).toBe(0);
  });
});
