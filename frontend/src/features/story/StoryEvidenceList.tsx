import { useState } from 'react';
import { Disclosure } from '@heroui/react';

import { Button } from '../../components/ui/Button';
import { locateEvidenceRange } from '../../domain/evidenceRange';
import {
  fetchStoryChapter,
  type StoryChapterRow,
} from '../../services/story';
import type { EvidenceSelection } from '../../state/documents';

type EvidenceReference = {
  source: string | null;
  locator: string | null;
  quote: string | null;
  revisionId: string | null;
  start: number | null;
  end: number | null;
  display: string;
};

function evidenceReference(value: unknown): EvidenceReference {
  if (typeof value === 'string') {
    return {
      source: null, locator: null, quote: null, revisionId: null, start: null, end: null, display: value,
    };
  }
  if (typeof value !== 'object' || value === null || Array.isArray(value)) {
    return {
      source: null, locator: null, quote: null, revisionId: null, start: null, end: null, display: '',
    };
  }
  const item = value as Record<string, unknown>;
  const text = (key: string) => typeof item[key] === 'string' && item[key].trim() ? item[key].trim() as string : null;
  const integer = (key: string) => {
    const parsed = typeof item[key] === 'number' || typeof item[key] === 'string' ? Number(item[key]) : NaN;
    return Number.isSafeInteger(parsed) && parsed >= 0 ? parsed : null;
  };
  const source = text('source');
  const locator = text('locator');
  const quote = text('quote');
  return {
    source,
    locator,
    quote,
    revisionId: text('revision_id'),
    start: integer('start'),
    end: integer('end'),
    display: [source, locator, quote].filter((part): part is string => Boolean(part)).join(' · '),
  };
}

function sameProjectPath(source: string, chapterPath: string): boolean {
  return source.replace(/\\/g, '/') === chapterPath.replace(/\\/g, '/');
}

function failureText(result: { kind: string; detail?: string; message?: string }): string {
  if (result.kind === 'unauthorized') return '登录状态已失效，未跳转。';
  if (result.kind === 'not-found') return '来源章节已不存在，未跳转。';
  if (result.kind === 'refused') return `${result.message ?? '服务端拒绝读取来源'}，未跳转。`;
  if (result.kind === 'failed') return `${result.detail ?? '来源读取失败'}，未跳转。`;
  return '来源当前不可读取，未跳转。';
}

export function StoryEvidenceList({
  projectId,
  evidence,
  chapters,
  chaptersLoading,
  chaptersError,
  onOpenEvidence,
}: {
  projectId: string;
  evidence: unknown[];
  chapters: StoryChapterRow[] | null;
  chaptersLoading: boolean;
  chaptersError: string | null;
  onOpenEvidence: (path: string, selection: EvidenceSelection) => void;
}) {
  const [openingKey, setOpeningKey] = useState<string | null>(null);
  const [outcomes, setOutcomes] = useState<Record<string, string>>({});

  const openEvidence = async (key: string, reference: EvidenceReference, chapter: StoryChapterRow) => {
    if (
      !reference.quote || reference.start === null || reference.end === null ||
      !reference.revisionId || reference.end <= reference.start || openingKey !== null
    ) return;
    setOpeningKey(key);
    setOutcomes((current) => ({ ...current, [key]: '' }));
    try {
      const result = await fetchStoryChapter(projectId, chapter.id);
      if (result.kind !== 'ok') {
        setOutcomes((current) => ({ ...current, [key]: failureText(result) }));
        return;
      }
      const current = result.chapter;
      if (
        current.project_id !== projectId ||
        !sameProjectPath(reference.source ?? '', current.note_path) ||
        current.current_revision_id !== reference.revisionId ||
        !current.content_hash
      ) {
        setOutcomes((previous) => ({ ...previous, [key]: '来源版本已变化，未跳转。' }));
        return;
      }
      const selection: EvidenceSelection = {
        start: reference.start,
        end: reference.end,
        quote: reference.quote,
        expectedFingerprint: current.content_hash,
      };
      if (!locateEvidenceRange(current.content, selection)) {
        setOutcomes((previous) => ({ ...previous, [key]: '来源定位已失效，引文与当前正文不符，未跳转。' }));
        return;
      }
      onOpenEvidence(current.note_path, selection);
      setOutcomes((previous) => ({ ...previous, [key]: '已请求打开并定位原文。' }));
    } catch {
      setOutcomes((previous) => ({ ...previous, [key]: '来源读取失败，未跳转。' }));
    } finally {
      setOpeningKey(null);
    }
  };

  return (
    <Disclosure className="mt-1 text-meta">
      <Disclosure.Heading>
        <Disclosure.Trigger className="flex items-center gap-1 rounded-control text-ink-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
          原文证据（{evidence.length}）
          <Disclosure.Indicator />
        </Disclosure.Trigger>
      </Disclosure.Heading>
      <Disclosure.Content>
        <Disclosure.Body className="mt-1 motion-reduce:transition-none">
          <ul className="space-y-1 text-ink-2">
            {evidence.map((item, index) => {
          const reference = evidenceReference(item);
          const key = `${projectId}:${JSON.stringify([
            reference.source, reference.locator, reference.quote, reference.revisionId,
            reference.start, reference.end, reference.display,
          ])}`;
          const chapter = reference.source && chapters
            ? chapters.find((candidate) => sameProjectPath(candidate.note_path, reference.source!))
            : undefined;
          const bound = Boolean(
            chapter && reference.revisionId && reference.quote && reference.start !== null &&
            reference.end !== null && reference.end > reference.start,
          );
          const fresh = bound && chapter?.current_revision_id === reference.revisionId;
          return (
            <li key={`${key}:${index}`} className="break-words">
              <p>{reference.display || '证据格式无法识别。'}</p>
              {chaptersLoading ? <p className="text-ink-3">正在读取章节版本索引，暂不能跳转。</p> : null}
              {!chaptersLoading && chaptersError ? (
                <p className="text-ink-3">{chaptersError}，暂不能验证来源。</p>
              ) : null}
              {!chaptersLoading && !chaptersError && !chapter ? (
                <p className="text-ink-3">来源未匹配到本项目章节，无法验证版本与定位。</p>
              ) : null}
              {!chaptersLoading && !chaptersError && chapter && !bound ? (
                <p className="text-ink-3">证据未绑定章节版本和精确位置，无法安全跳转。</p>
              ) : null}
              {!chaptersLoading && !chaptersError && bound && !fresh ? (
                <p className="text-ink-3">来源版本已过期（当前 {chapter?.current_revision_id}）。</p>
              ) : null}
              {!chaptersLoading && !chaptersError && fresh && chapter ? (
                <Button
                  size="xs"
                  variant="quiet"
                  disabled={openingKey !== null}
                  onClick={() => void openEvidence(key, reference, chapter)}
                >
                  {openingKey === key ? '正在核对…' : '核对并打开原文'}
                </Button>
              ) : null}
              {outcomes[key] ? <p role="status" className="text-ink-3">{outcomes[key]}</p> : null}
            </li>
          );
            })}
          </ul>
        </Disclosure.Body>
      </Disclosure.Content>
    </Disclosure>
  );
}
