import { useEffect, useState } from 'react';

import { Button } from '../../../components/ui/Button';
import { fetchEntity } from '../../../services/story';

type Resolution = {
  identity: string;
} & ({ kind: 'loading' } | { kind: 'ready'; name: string } | { kind: 'failed' | 'missing'; message: string });

/** References keep their stable ID in storage; the author reads the current project-scoped name. */
export function MaterialReferenceValue({ projectId, entityId, onOpen }: {
  projectId: string;
  entityId: string;
  onOpen?: (entityId: string) => void;
}) {
  const identity = JSON.stringify([projectId, entityId]);
  const [resolution, setResolution] = useState<Resolution>({ identity, kind: 'loading' });
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    let live = true;
    setResolution({ identity, kind: 'loading' });
    void fetchEntity(projectId, entityId).then((result) => {
      if (!live) return;
      if (result.kind === 'ok' && result.entity.id === entityId && result.entity.project_id === projectId) {
        setResolution({ identity, kind: 'ready', name: result.entity.name });
      } else if (result.kind === 'not-found') {
        setResolution({ identity, kind: 'missing', message: '关联资料已不存在或不可访问' });
      } else {
        setResolution({ identity, kind: 'failed', message: result.kind === 'unauthorized' ? '无权读取关联资料' : '关联资料读取失败' });
      }
    }).catch(() => {
      if (live) setResolution({ identity, kind: 'failed', message: '关联资料读取失败' });
    });
    return () => { live = false; };
  }, [projectId, entityId, identity, retry]);

  // A project/target switch must not briefly paint the previous target's name before the effect runs.
  if (resolution.identity !== identity || resolution.kind === 'loading') {
    return <span className="text-ink-2">正在读取关联资料…</span>;
  }
  if (resolution.kind === 'ready') return onOpen ? (
    <Button size="xs" variant="quiet" aria-label={`打开资料 ${resolution.name}`} onClick={() => onOpen(entityId)}>{resolution.name}</Button>
  ) : <span>{resolution.name}</span>;
  return (
    <span className="inline-flex flex-wrap items-center gap-1 text-ink-2">
      <span>{resolution.message}</span>
      <Button size="xs" variant="quiet" aria-label="重新读取关联资料" onClick={() => setRetry((value) => value + 1)}>重试</Button>
    </span>
  );
}
