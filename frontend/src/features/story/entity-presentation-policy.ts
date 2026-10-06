export const ENTITY_PRESENTATION_KINDS = [
  'world', 'character', 'organization', 'faction', 'place', 'location', 'term',
  'world_rule', 'object', 'item', 'event', 'thread', 'fact',
] as const;

export type PersistedStoryEntityKind = (typeof ENTITY_PRESENTATION_KINDS)[number];
export type LegacyEntityManager = 'events' | 'threads' | 'facts';
export type CanonicalStoryEntityKind =
  | 'world' | 'character' | 'organization' | 'faction' | 'place'
  | 'term' | 'world_rule' | 'object' | 'event' | 'thread' | 'fact';
export type EntityProfileEditor =
  | 'world' | 'character' | 'organization' | 'faction' | 'place' | 'term'
  | 'world_rule' | 'object' | 'specialized_compatibility' | 'none';

export interface EntityDetailSections {
  relationshipSummary: boolean;
  evidence: boolean;
  timeline: boolean;
  scope: boolean;
  relationships: boolean;
  cognitions: boolean;
  facts: boolean;
  worldRuleOwnershipSummary: boolean;
}

export interface EntityPresentationPolicy {
  kind: CanonicalStoryEntityKind | 'unknown';
  canonicalKind: CanonicalStoryEntityKind | null;
  profileEditor: EntityProfileEditor;
  readOnlyCompatibility: boolean;
  legacyEntry: '事件' | '故事线' | '事实' | null;
  legacyManager: LegacyEntityManager | null;
  sections: EntityDetailSections;
}

const CHARACTER_SECTIONS: EntityDetailSections = {
  relationshipSummary: true, evidence: true, timeline: true, scope: true,
  relationships: true, cognitions: true, facts: true, worldRuleOwnershipSummary: false,
};
const WORLD_RULE_SECTIONS: EntityDetailSections = {
  relationshipSummary: false, evidence: true, timeline: false, scope: false,
  relationships: false, cognitions: false, facts: false, worldRuleOwnershipSummary: false,
};
const ASSOCIATED_MATERIAL_SECTIONS: EntityDetailSections = {
  relationshipSummary: true, evidence: true, timeline: true, scope: true,
  relationships: true, cognitions: false, facts: true, worldRuleOwnershipSummary: false,
};
const PLACE_SECTIONS: EntityDetailSections = {
  ...ASSOCIATED_MATERIAL_SECTIONS,
  // Authors can record what a character knows about a place without assigning the place a POV.
  cognitions: true,
};
const PROFILE_ONLY_SECTIONS: EntityDetailSections = {
  relationshipSummary: false, evidence: true, timeline: false, scope: false,
  relationships: false, cognitions: false, facts: false, worldRuleOwnershipSummary: false,
};
const WORLD_SECTIONS: EntityDetailSections = {
  relationshipSummary: false, evidence: true, timeline: false, scope: false,
  relationships: false, cognitions: false, facts: false, worldRuleOwnershipSummary: true,
};
const SPECIALIZED_COMPATIBILITY_SECTIONS: EntityDetailSections = {
  relationshipSummary: false, evidence: false, timeline: false, scope: false,
  relationships: false, cognitions: false, facts: false, worldRuleOwnershipSummary: false,
};

const POLICIES: Readonly<Record<PersistedStoryEntityKind, EntityPresentationPolicy>> = {
  world: {
    kind: 'world', canonicalKind: 'world', profileEditor: 'world', readOnlyCompatibility: false,
    legacyEntry: null, legacyManager: null, sections: WORLD_SECTIONS,
  },
  character: {
    kind: 'character', canonicalKind: 'character', profileEditor: 'character', readOnlyCompatibility: false,
    legacyEntry: null, legacyManager: null, sections: CHARACTER_SECTIONS,
  },
  organization: {
    kind: 'organization', canonicalKind: 'organization', profileEditor: 'organization', readOnlyCompatibility: false,
    legacyEntry: null, legacyManager: null, sections: ASSOCIATED_MATERIAL_SECTIONS,
  },
  faction: {
    kind: 'faction', canonicalKind: 'faction', profileEditor: 'faction', readOnlyCompatibility: false,
    legacyEntry: null, legacyManager: null, sections: ASSOCIATED_MATERIAL_SECTIONS,
  },
  place: {
    kind: 'place', canonicalKind: 'place', profileEditor: 'place', readOnlyCompatibility: false,
    legacyEntry: null, legacyManager: null, sections: PLACE_SECTIONS,
  },
  location: {
    kind: 'place', canonicalKind: 'place', profileEditor: 'place', readOnlyCompatibility: false,
    legacyEntry: null, legacyManager: null, sections: PLACE_SECTIONS,
  },
  term: {
    kind: 'term', canonicalKind: 'term', profileEditor: 'term', readOnlyCompatibility: false,
    legacyEntry: null, legacyManager: null, sections: PROFILE_ONLY_SECTIONS,
  },
  world_rule: {
    kind: 'world_rule', canonicalKind: 'world_rule', profileEditor: 'world_rule', readOnlyCompatibility: false,
    legacyEntry: null, legacyManager: null, sections: WORLD_RULE_SECTIONS,
  },
  object: {
    kind: 'object', canonicalKind: 'object', profileEditor: 'object', readOnlyCompatibility: false,
    legacyEntry: null, legacyManager: null, sections: ASSOCIATED_MATERIAL_SECTIONS,
  },
  item: {
    kind: 'object', canonicalKind: 'object', profileEditor: 'object', readOnlyCompatibility: false,
    legacyEntry: null, legacyManager: null, sections: ASSOCIATED_MATERIAL_SECTIONS,
  },
  event: {
    kind: 'event', canonicalKind: 'event', profileEditor: 'specialized_compatibility', readOnlyCompatibility: true,
    legacyEntry: '事件', legacyManager: 'events', sections: SPECIALIZED_COMPATIBILITY_SECTIONS,
  },
  thread: {
    kind: 'thread', canonicalKind: 'thread', profileEditor: 'specialized_compatibility', readOnlyCompatibility: true,
    legacyEntry: '故事线', legacyManager: 'threads', sections: SPECIALIZED_COMPATIBILITY_SECTIONS,
  },
  fact: {
    kind: 'fact', canonicalKind: 'fact', profileEditor: 'specialized_compatibility', readOnlyCompatibility: true,
    legacyEntry: '事实', legacyManager: 'facts', sections: SPECIALIZED_COMPATIBILITY_SECTIONS,
  },
};

/**
 * 普通资料（`generic`，也就是自定义类型默认的底）：作者能读简介、能加**扩展属性**、能允许关联、能看来源；
 * 不冒充任何预设档案（没有档案编辑器、没有认知/时间线/事实/世界规则归属）。
 *
 * 它不在 `ENTITY_PRESENTATION_KINDS`（那 13 个是历史持久 kind）里，所以不走那张表，单独一支。
 */
const GENERIC_SECTIONS: EntityDetailSections = {
  relationshipSummary: false, evidence: true, timeline: false, scope: false,
  relationships: true, cognitions: false, facts: false, worldRuleOwnershipSummary: false,
};

const GENERIC_POLICY: EntityPresentationPolicy = {
  kind: 'unknown', canonicalKind: null, profileEditor: 'none', readOnlyCompatibility: false,
  legacyEntry: null, legacyManager: null, sections: GENERIC_SECTIONS,
};

const UNKNOWN_POLICY: EntityPresentationPolicy = {
  kind: 'unknown', canonicalKind: null, profileEditor: 'none', readOnlyCompatibility: true,
  legacyEntry: null, legacyManager: null, sections: SPECIALIZED_COMPATIBILITY_SECTIONS,
};

export function getEntityPresentationPolicy(kind: string): EntityPresentationPolicy {
  const clean = String(kind || '').trim().toLowerCase();
  // 普通资料是“正典以外”的通用档：不落进未知档（那会让作者连扩展属性都加不了）。
  if (clean === 'generic') return GENERIC_POLICY;
  return POLICIES[clean as PersistedStoryEntityKind] ?? UNKNOWN_POLICY;
}
