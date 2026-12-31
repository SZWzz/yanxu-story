import { describe, expect, it } from 'vitest';
import {
  authorErrorDetail, canonProposalKindLabel, continuitySourceKindLabel, continuityStatusLabel,
  errorCodeLabel, runStatusLabel, settlementStatusLabel,
} from './authorLabels';

describe('作者看到的操作与结果', () => {
  it('说明章与章之间的关系和需要重新核对的内容', () => {
    expect(continuityStatusLabel('predecessor_changed')).toBe('上一章蓝图有改动');
    expect(continuitySourceKindLabel('blueprint_exit')).toBe('蓝图中的章末安排');
    expect(settlementStatusLabel('pending')).toBe('待生成章末回顾');
    expect(canonProposalKindLabel('story_changeset')).toBe('一组故事资料修改');
  });

  it('保留失败原因及不确定性，不把未知结果当成已保存', () => {
    expect(runStatusLabel('outcome_unknown')).toBe('结果待核对');
    expect(errorCodeLabel('invalid_model_output')).toContain('模型的回复无法使用');
    expect(errorCodeLabel('provider_timeout')).toContain('超时');
    expect(errorCodeLabel('provider_invalid_output')).toContain('无法使用');
    expect(errorCodeLabel('provider_auth_error')).toContain('检查');
    expect(errorCodeLabel('future_service_failure')).toBe('暂时无法确定原因');
  });
});

it('把连接和权限问题说清楚，保留具体原因，不直接展示内部错误码', () => {
  expect(authorErrorDetail('deliveries 不是一行列表')).toContain('无法读取');
  expect(authorErrorDetail('delivery preview 缺少章节列表')).toContain('无法读取');
  expect(authorErrorDetail('network')).toContain('连接');
  expect(authorErrorDetail('http_403')).toContain('权限');
  expect(authorErrorDetail('HTTP 503')).toContain('暂时');
  expect(authorErrorDetail('http_409')).toContain('核对');
  expect(authorErrorDetail('provider_invalid_output')).toContain('无法使用');
  expect(authorErrorDetail('章节已归档')).toBe('章节已归档');
  expect(authorErrorDetail('unknown_job_error')).not.toContain('unknown_job_error');
});
