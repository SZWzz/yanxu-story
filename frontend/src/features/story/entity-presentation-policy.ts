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

const UNKNOWN_POLICY: EntityPresentationPolicy = {
  kind: 'unknown', canonicalKind: null, profileEditor: 'none', readOnlyCompatibility: true,
  legacyEntry: null, legacyManager: null, sections: SPECIALIZED_COMPATIBILITY_SECTIONS,
};

export function getEntityPresentationPolicy(kind: string): EntityPresentationPolicy {
  return POLICIES[kind as PersistedStoryEntityKind] ?? UNKNOWN_POLICY;
}
