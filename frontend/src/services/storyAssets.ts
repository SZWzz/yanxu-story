import type { Failure, NotFound, Refused, Unauthorized, UnknownOutcome } from './storyTypes';
import {
  STORY_ENDPOINT as ENDPOINT,
  detailOf,
  isTransport,
  pageRowsOf,
  refused,
  send,
  storyQuery as query,
  unknownWriteOutcome,
  type HttpTransportResult,
} from './storyClient';

export interface StoryAssetRow {
  id: string;
  project_id: string;
  record_type: string;
  record_id: string;
  /** 槽：portrait / scene / illustration / emblem —— 比例由它决定。 */
  role: string;
  /** `POST /upload-media` 回来的相对路径；像素文件不在库里。 */
  media_path: string;
  label: string;
  created_at: string;
  updated_at: string;
}

export type StoryAssetsResult =
  | { kind: 'ok'; assets: StoryAssetRow[]; hasMore: boolean }
  | Unauthorized
  | Failure;
export type StoryAssetWriteResult =
  | { kind: 'ok'; asset: StoryAssetRow }
  | NotFound
  | Refused
  | Unauthorized
  | Failure
  | UnknownOutcome;

export async function fetchStoryAssets(
  projectId: string,
  args: { recordType: string; recordId: string; limit?: number; offset?: number },
): Promise<StoryAssetsResult> {
  const result = await send('GET', `${ENDPOINT}/assets?${query(projectId, {
    record_type: args.recordType,
    record_id: args.recordId,
    limit: args.limit ?? 50,
    offset: args.offset ?? 0,
  })}`);
  if (isTransport(result)) return result;
  const page = pageRowsOf<StoryAssetRow>(result.payload, 'assets');
  if (page === null) return { kind: 'failed', detail: 'assets 响应缺少列表或 has_more' };
  return { kind: 'ok', assets: page.rows, hasMore: page.hasMore };
}

function assetWriteResult(result: HttpTransportResult): StoryAssetWriteResult {
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const asset = result.payload as Partial<StoryAssetRow> | null;
  if (typeof asset?.id !== 'string') return { kind: 'failed', detail: 'asset 响应缺少 id' };
  return { kind: 'ok', asset: asset as StoryAssetRow };
}

/** 把已上传的图片挂到某个槽；同一个槽再挂一次是换图。 */
export async function attachStoryAsset(
  projectId: string,
  args: { recordType: string; recordId: string; role: string; mediaPath: string; label?: string },
): Promise<StoryAssetWriteResult> {
  const result = await send('POST', `${ENDPOINT}/assets?${query(projectId, {})}`, {
    record_type: args.recordType,
    record_id: args.recordId,
    role: args.role,
    media_path: args.mediaPath,
    label: args.label ?? '',
  });
  return assetWriteResult(result);
}

export async function removeStoryAsset(projectId: string, assetId: string): Promise<StoryAssetWriteResult> {
  const result = await send(
    'DELETE',
    `${ENDPOINT}/assets/${encodeURIComponent(assetId)}?${query(projectId, {})}`,
  );
  return assetWriteResult(result);
}

export async function uploadStoryMedia(
  projectId: string,
  file: File,
): Promise<{ kind: 'ok'; path: string; mediaType: string } | Refused | Unauthorized | Failure> {
  const form = new FormData();
  form.append('file', file);
  let response: Response;
  try {
    response = await fetch(`/api/upload-media?project_id=${encodeURIComponent(projectId)}`, {
      method: 'POST',
      credentials: 'same-origin',
      body: form,
    });
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'failed', detail: 'network' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload = (await response.json().catch(() => null)) as Record<string, unknown> | null;
  if (response.status >= 400) {
    return { kind: 'refused', message: detailOf(payload), code: `http_${response.status}` };
  }
  const path = typeof payload?.path === 'string' ? payload.path : '';
  if (path === '') return { kind: 'failed', detail: 'upload-media 响应缺少 path' };
  return { kind: 'ok', path, mediaType: typeof payload?.type === 'string' ? payload.type : '' };
}
