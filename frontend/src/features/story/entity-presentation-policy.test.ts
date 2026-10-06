import { describe, expect, it } from 'vitest';

import { ENTITY_PRESENTATION_KINDS, getEntityPresentationPolicy } from './entity-presentation-policy';

describe('entity presentation policy', () => {
  it('covers all 13 persisted kinds, including historical aliases and specialized records', () => {
    expect(ENTITY_PRESENTATION_KINDS).toEqual([
      'world', 'character', 'organization', 'faction', 'place', 'location', 'term',
      'world_rule', 'object', 'item', 'event', 'thread', 'fact',
    ]);
    expect(ENTITY_PRESENTATION_KINDS.every((kind) => getEntityPresentationPolicy(kind).kind !== 'unknown')).toBe(true);
  });

  it('routes the two historical aliases to their canonical domain profiles', () => {
    expect(getEntityPresentationPolicy('location').canonicalKind).toBe('place');
    expect(getEntityPresentationPolicy('item').canonicalKind).toBe('object');
  });

  it('八类预设资料各自有可挂载的档案编辑器（AM01 阅读态的前提）', () => {
    for (const kind of ['character', 'world', 'organization', 'faction', 'place', 'object', 'term', 'world_rule']) {
      expect(getEntityPresentationPolicy(kind).profileEditor).toBe(kind);
      expect(getEntityPresentationPolicy(kind).readOnlyCompatibility).toBe(false);
    }
  });

  it('keeps character and world-rule sections as they currently work', () => {
    expect(getEntityPresentationPolicy('character').sections).toEqual({
      relationshipSummary: true, evidence: true, timeline: true, scope: true,
      relationships: true, cognitions: true, facts: true, worldRuleOwnershipSummary: false,
    });
    expect(getEntityPresentationPolicy('world_rule').sections).toEqual({
      relationshipSummary: false, evidence: true, timeline: false, scope: false,
      relationships: false, cognitions: false, facts: false, worldRuleOwnershipSummary: false,
    });
  });

  it('shows each new material kind only the sections useful to that domain', () => {
    for (const kind of ['organization', 'faction', 'object', 'item']) {
      expect(getEntityPresentationPolicy(kind).sections).toEqual({
        relationshipSummary: true, evidence: true, timeline: true, scope: true,
        relationships: true, cognitions: false, facts: true, worldRuleOwnershipSummary: false,
      });
    }
    for (const kind of ['place', 'location']) {
      expect(getEntityPresentationPolicy(kind).sections).toEqual({
        relationshipSummary: true, evidence: true, timeline: true, scope: true,
        relationships: true, cognitions: true, facts: true, worldRuleOwnershipSummary: false,
      });
    }
    expect(getEntityPresentationPolicy('term').sections).toEqual({
      relationshipSummary: false, evidence: true, timeline: false, scope: false,
      relationships: false, cognitions: false, facts: false, worldRuleOwnershipSummary: false,
    });
    expect(getEntityPresentationPolicy('world').sections).toEqual({
      relationshipSummary: false, evidence: true, timeline: false, scope: false,
      relationships: false, cognitions: false, facts: false, worldRuleOwnershipSummary: true,
    });
  });

  it('marks old event, thread and fact entities read-only while directing authors to specialized areas', () => {
    for (const [kind, entry, manager] of [
      ['event', '事件', 'events'],
      ['thread', '故事线', 'threads'],
      ['fact', '事实', 'facts'],
    ]) {
      const policy = getEntityPresentationPolicy(kind);
      expect(policy.legacyEntry).toBe(entry);
      expect(policy.legacyManager).toBe(manager);
      expect(policy.readOnlyCompatibility).toBe(true);
      expect(policy.sections).toEqual({
        relationshipSummary: false, evidence: false, timeline: false, scope: false,
        relationships: false, cognitions: false, facts: false, worldRuleOwnershipSummary: false,
      });
    }
    for (const kind of ENTITY_PRESENTATION_KINDS.filter((item) => !['event', 'thread', 'fact'].includes(item))) {
      expect(getEntityPresentationPolicy(kind).legacyManager).toBeNull();
    }
    expect(getEntityPresentationPolicy('not-a-kind')).toMatchObject({ kind: 'unknown', legacyManager: null });
  });
});


describe('普通资料（generic）的档位', () => {
  it('不落进未知只读档：留简介、扩展属性、允许关联与来源，不挂认知/时间线/事实', () => {
    const policy = getEntityPresentationPolicy('generic');

    expect(policy.readOnlyCompatibility).toBe(false);
    expect(policy.profileEditor).toBe('none');
    expect(policy.legacyManager).toBeNull();
    expect(policy.sections).toEqual({
      relationshipSummary: false,
      evidence: true,
      timeline: false,
      scope: false,
      relationships: true,
      cognitions: false,
      facts: false,
      worldRuleOwnershipSummary: false,
    });
  });

  it('真未知的 kind 仍旧是只读未知档（没有跟着一起放开）', () => {
    const policy = getEntityPresentationPolicy('mystery-kind');

    expect(policy.readOnlyCompatibility).toBe(true);
    expect(policy.profileEditor).toBe('none');
  });
});
