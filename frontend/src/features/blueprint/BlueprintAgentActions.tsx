import { Button } from '../../components/ui/Button';
import { isBookScope } from './types';

/**
 * 蓝图的 AI 动作入口（B09）。
 *
 * 两个动作都只做一件事：把**自然语言的、可编辑的**请求填进 Composer。发送权在作者手里 ——
 * 这里不调用任何发送接口，也不指定工具、Provider 或来源；蓝图目标引用由服务端在读取时给出。
 *
 * 已有输入必须保留：作者正在写的别的请求不会被这条预填吃掉（追加，不替换）。真的没有输入时
 * 才直接填入，并在界面上说清是「已追加」还是「已填入」。
 */

const REQUEST_BY_SCOPE = {
  book: '请阅读当前全书蓝图，并拟定一份完整的全书蓝图提案供我审阅。提案只会作为待选版本保存，不要直接采用。',
  chapter: '请阅读当前章节蓝图，并拟定一份完整的章节蓝图提案供我审阅。提案只会作为待选版本保存，不要直接采用。',
} as const;

export function blueprintRequestFor(scopeKey: string): string {
  return isBookScope(scopeKey) ? REQUEST_BY_SCOPE.book : REQUEST_BY_SCOPE.chapter;
}

/** 追加语义：已有文字原样保留，中间空一行。 */
export function mergeBlueprintRequest(currentDraft: string, request: string): string {
  const existing = (currentDraft ?? '').trimEnd();
  return existing ? `${existing}\n\n${request}` : request;
}

const STYLE_PROFILE_PROMPT =
  '请先调用 read_blueprint(scope_key="book") 读取当前全书蓝图，然后根据我的创作风格要求调整 style_profile（叙事视角距离 pov_distance、句式节奏 sentence_rhythm、默认场景子集 default_scene_type、AI 腔抑制 anti_ai_strictness、自定义禁用词 custom_banned_phrases）及 reference_isolation（参考隔离专名），并通过 stage_blueprint_proposal 暂存提案供我在页面审阅采用：';

export function BlueprintAgentActions({
  scopeKey,
  sessionId,
  currentDraft,
  chapterBeatsPrompt,
  onPrefill,
}: {
  scopeKey: string;
  /** 没有会话时不能预填：作者要先选择或新建一个任务。 */
  sessionId: string | null;
  currentDraft: string;
  chapterBeatsPrompt?: string;
  /** 写入 Composer 草稿；调用方负责真正保存草稿，**不发送**。 */
  onPrefill: (text: string) => void;
}) {
  const book = isBookScope(scopeKey);
  const request = blueprintRequestFor(scopeKey);
  const appended = currentDraft.trim().length > 0;

  return (
    <section aria-label="蓝图 AI 动作" className="mt-2 border-t border-line-soft pt-3" data-testid="blueprint-agent-actions">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-ui font-semibold text-ink">让 AI 拟定提案</h3>
        <span className="text-ui text-ink-3">
          {!sessionId
            ? '先选择或新建一个对话，再发起 AI 规划'
            : appended
              ? '追加到现有输入，不替换、也不自动发送'
              : '只填入输入区，由你决定是否发送'}
        </span>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {book ? (
            <Button
              size="sm"
              variant="quiet"
              disabled={!sessionId}
              onClick={() => onPrefill(mergeBlueprintRequest(currentDraft, STYLE_PROFILE_PROMPT))}
            >
              让助手配文风
            </Button>
          ) : chapterBeatsPrompt ? (
            <Button
              size="sm"
              variant="quiet"
              disabled={!sessionId}
              onClick={() => onPrefill(mergeBlueprintRequest(currentDraft, chapterBeatsPrompt))}
            >
              带节拍去写正文
            </Button>
          ) : null}
          <Button
            size="sm"
            variant="secondary"
            disabled={!sessionId}
            onClick={() => onPrefill(mergeBlueprintRequest(currentDraft, request))}
          >
            {book ? '拟定全书蓝图提案' : '拟定章节蓝图提案'}
          </Button>
        </div>
      </div>
      <p className="mt-1 text-meta text-ink-3" data-testid="blueprint-request-text">
        请求预览：{request}
      </p>
    </section>
  );
}
