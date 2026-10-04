export interface ProfileFieldDefinition {
  id: string;
  label: string;
  maxLength: number;
  placeholder: string;
}

export type ProfileDraft = Record<string, string>;

export function profileToDraft(fields: readonly ProfileFieldDefinition[], profile: object): ProfileDraft {
  const values = profile as Record<string, unknown>;
  return Object.fromEntries(fields.map(({ id }) => [id, typeof values[id] === 'string' ? values[id] : '']));
}

export function profileFromDraft(fields: readonly ProfileFieldDefinition[], draft: Readonly<ProfileDraft>): Record<string, string> {
  return Object.fromEntries(
    fields
      .map(({ id }) => [id, (draft[id] ?? '').trim()] as const)
      .filter(([, value]) => value.length > 0),
  );
}

export function sameProfileDraft(
  fields: readonly ProfileFieldDefinition[],
  draft: Readonly<ProfileDraft>,
  profile: object,
): boolean {
  return JSON.stringify(profileFromDraft(fields, draft))
    === JSON.stringify(profileFromDraft(fields, profileToDraft(fields, profile)));
}
