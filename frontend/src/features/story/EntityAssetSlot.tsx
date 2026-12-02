import { useEffect, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { mediaUrl } from '../../domain/preview';
import {
  attachStoryAsset,
  fetchStoryAssets,
  removeStoryAsset,
  uploadStoryMedia,
  type StoryAssetRow,
} from '../../services/story';

/**
 * 形象图槽位：四种资料类型四个比例，一个槽只放一张。
 *
 * 三条界线：
 * 1. **上传与挂靠是两步**：像素走 `POST /upload-media`，挂靠走 `POST /story/assets`。
 *    上传成功而挂靠失败时文件在、槽还空着，界面必须说清是哪一步没成，不能合成一句「加图失败」。
 * 2. **空槽一律 72×96**：多数资料会长期空着，槽的大小不能随有没有图改变 ——
 *    否则卡片会因为「这张还没配图」而忽宽忽窄。
 * 3. **图不进 prompt**：这个组件只读作者侧接口；上下文那一面只拿得到张数（`asset_count`）。
 */

type SlotSpec = { role: string; label: string; width: number; height: number };

/** 四种类型四个比例；其它类型没有形象图这一栏，不画一个空槽假装有。 */
export const ASSET_SLOTS: Record<string, SlotSpec> = {
  character: { role: 'portrait', label: '立绘', width: 3, height: 4 },
  place: { role: 'scene', label: '场景图', width: 3, height: 2 },
  world: { role: 'illustration', label: '示意图', width: 1, height: 1 },
  worldview: { role: 'illustration', label: '示意图', width: 1, height: 1 },
  organization: { role: 'emblem', label: '徽记', width: 1, height: 1 },
};

type Load =
  | { kind: 'loading' }
  | { kind: 'ready'; asset: StoryAssetRow | null }
  | { kind: 'failed'; message: string };

export function EntityAssetSlot({
  projectId,
  recordType,
  recordId,
  entityKind,
  refreshToken,
  initial,
  compactEmpty = false,
}: {
  projectId: string;
  recordType: string;
  recordId: string;
  entityKind: string;
  refreshToken: number;
  /** 空槽里那个字（设计 204 的「沈」）：名字的首字，由调用方给。 */
  initial?: string;
  /** The reading dossier uses a smaller upload placeholder; attached artwork keeps its original ratio. */
  compactEmpty?: boolean;
}) {
  const spec = ASSET_SLOTS[entityKind];
  const [state, setState] = useState<Load>({ kind: 'loading' });
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!spec) return;
    let live = true;
    setState({ kind: 'loading' });
    setNotice(null);
    void fetchStoryAssets(projectId, { recordType, recordId }).then((result) => {
      if (!live) return;
      if (result.kind !== 'ok') {
        setState({ kind: 'failed', message: result.kind === 'unauthorized' ? '需要登录。' : '图片槽读不到。' });
        return;
      }
      setState({ kind: 'ready', asset: result.assets.find((row) => row.role === spec.role) ?? null });
    });
    return () => {
      live = false;
    };
    // spec 由 entityKind 推出，依赖 kind 就够，不必依赖对象本身。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, recordType, recordId, entityKind, refreshToken]);

  if (!spec) return null;

  async function attach(path: string) {
    const attached = await attachStoryAsset(projectId, {
      recordType, recordId, role: spec!.role, mediaPath: path, label: spec!.label,
    });
    if (attached.kind === 'ok') {
      setState({ kind: 'ready', asset: attached.asset });
      setNotice(`已挂上${spec!.label}。`);
      return;
    }
    // 上传成了、挂靠没成：说清是哪一步，作者才知道文件还在不在。
    setNotice(
      attached.kind === 'refused'
        ? `图上传了，但挂靠没有被收下（${attached.code}）：${attached.message}`
        : '图上传了，但挂靠没有送达；文件还在，槽还空着。',
    );
  }

  async function onFile(file: File | undefined) {
    if (!file) return;
    setBusy(true);
    setNotice(null);
    const uploaded = await uploadStoryMedia(projectId, file);
    if (uploaded.kind !== 'ok') {
      setBusy(false);
      setNotice(
        uploaded.kind === 'refused'
          ? `上传没有被收下（${uploaded.code}）：${uploaded.message}`
          : uploaded.kind === 'unauthorized'
            ? '需要登录。'
            : '上传没有送达。',
      );
      return;
    }
    await attach(uploaded.path);
    setBusy(false);
    if (fileRef.current) fileRef.current.value = '';
  }

  async function detach(asset: StoryAssetRow) {
    setBusy(true);
    setNotice(null);
    const removed = await removeStoryAsset(projectId, asset.id);
    setBusy(false);
    if (removed.kind === 'ok') {
      setState({ kind: 'ready', asset: null });
      setNotice('已摘掉这张图。');
      return;
    }
    setNotice(removed.kind === 'refused' ? `没有摘掉（${removed.code}）：${removed.message}` : '没有摘掉。');
  }

  const asset = state.kind === 'ready' ? state.asset : null;
  // 空态一律 72×96；有图时高度随类型（比例就是类型的性质），宽度始终 72。
  const boxHeight = asset ? Math.round((72 * spec.height) / spec.width) : 96;

  return (
    <section aria-label={`形象图 · ${spec.label}`} data-testid="entity-asset-slot" className="shrink-0">
      {state.kind === 'ready' ? (
        asset ? (
          <div
            className="overflow-hidden rounded-chip border border-line bg-inset"
            style={{ width: 72, height: boxHeight }}
          >
            {/* 永不裁切：contain 而不是 cover，留边由 inset 底填。 */}
            <img
              src={mediaUrl(projectId, asset.media_path)}
              alt={`${spec.label}：${asset.label || spec.label}`}
              className="h-full w-full object-contain"
            />
          </div>
        ) : (
          // 空槽就是上传入口（设计 204 的那一格）：大小固定 72×96，
          // 里面是名字首字与「＋ 立绘」，没有图也占同样的地方。
          <button
            type="button"
            data-testid="entity-asset-empty"
            disabled={busy}
            onClick={() => fileRef.current?.click()}
            className="grid place-items-center rounded-chip bg-inset text-ink-3 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-50"
            style={{ width: compactEmpty ? 64 : 72, height: compactEmpty ? 64 : 96 }}
          >
            {initial ? <span className="text-title text-ink-2">{initial}</span> : null}
            <span className="text-meta">＋ {spec.label}</span>
          </button>
        )
      ) : null}

      {state.kind === 'loading' ? (
        <p className="text-meta text-ink-3">读取图片槽…</p>
      ) : null}
      {state.kind === 'failed' ? <p role="alert" className="text-meta text-red">{state.message}</p> : null}

      {state.kind === 'ready' ? (
        <div className="mt-1 flex flex-wrap items-center gap-1">
          <input
            ref={fileRef}
            type="file"
            accept="image/*"
            aria-label={`上传${spec.label}`}
            className="hidden"
            onChange={(event) => void onFile(event.target.files?.[0])}
          />
          {asset ? (
            <Button size="xs" variant="quiet" disabled={busy} onClick={() => fileRef.current?.click()}>
              换{spec.label}
            </Button>
          ) : null}
          {asset ? (
            <Button size="xs" variant="quiet" disabled={busy} onClick={() => void detach(asset)}>
              摘掉
            </Button>
          ) : null}
        </div>
      ) : null}

      {notice ? (
        <p data-testid="asset-notice" className="mt-1 max-w-[160px] text-meta text-ink-3">
          {notice}
        </p>
      ) : null}
    </section>
  );
}
