export type SimulationRoleKind = 'director' | 'character' | 'analyst' | 'critic';
export type SimulationTopologyKind = 'router' | 'round_robin' | 'fanout_gather' | 'handoff';
export type RoomMode = 'simulation' | 'collaboration' | 'group_chat';
export type AgentAvatarColor = 'accent' | 'neutral' | 'orange' | 'green' | 'red';
export type AgentResponseStyle = 'default' | 'concise' | 'detailed' | 'critical' | 'creative';
export type AgentApprovalMode = 'inherit' | 'ask' | 'auto' | 'full';

export interface AgentFallbackModel {
  provider: string;
  model: string;
}

export interface AgentModelProfile {
  reasoning_effort?: string;
  context_window_override?: number | null;
  max_output_tokens?: number | null;
  temperature?: number | null;
  top_p?: number | null;
  timeout_seconds?: number | null;
  max_retries?: number;
  fallback_policy?: 'strict' | 'chain';
  fallback_models?: AgentFallbackModel[];
}

export interface AgentContextPolicy {
  perspective?: 'author' | 'pov' | 'chapter_bounded';
  chapter_scope?: string;
  inject_blueprint?: boolean;
  inject_world_rules?: boolean;
  inject_style_card?: boolean;
  inject_resources?: boolean;
  history_window?: number;
  memory_write_mode?: 'read_only' | 'ask' | 'auto';
  memory_inject_limit?: number;
  inject_private_skills_body?: boolean;
}

export interface AgentGroupPolicy {
  participation_mode?: 'free' | 'mention_only';
  skip_bias?: 'balanced' | 'selective' | 'active';
}

export interface AgentSoulSections {
  mission?: string;
  constraints?: string;
  tone?: string;
  output_format?: string;
  examples?: string;
  extra?: string;
}

export interface AgentExtensionsSummary {
  skills_enabled: number;
  skills_total: number;
  private_skills_count: number;
  plugins_enabled: number;
  plugins_total: number;
}

export interface SoulTemplate {
  id: string;
  label: string;
  description: string;
  sections: AgentSoulSections;
}

export interface VerifierDescriptor {
  id: string;
  label: string;
  description: string;
}

export interface AgentTemplate {
  id: string;
  name: string;
  role_kind: SimulationRoleKind;
  avatar_color: AgentAvatarColor;
  response_style: AgentResponseStyle;
  soul_template_id: string;
  allowed_tools: string[];
}

export interface AgentCapabilities {
  project_id: string;
  tools: Array<{ id: string; label: string; description: string }>;
  styles: Array<{ id: AgentResponseStyle; label: string }>;
  approval_modes: Array<{ id: AgentApprovalMode; label: string; description: string }>;
  avatar_colors: AgentAvatarColor[];
  verifiers?: VerifierDescriptor[];
  soul_templates?: SoulTemplate[];
  agent_templates?: AgentTemplate[];
}

export interface SimulationCastMember {
  actor_id: string;
  role_kind: SimulationRoleKind;
  name: string;
  entity_id?: string;
  persona_prompt?: string;
  model?: string;
  allowed_tools?: string[];
  max_requests?: number;
}

export interface SimulationPreset {
  preset_id: string;
  title: string;
  description: string;
  topology_kind: SimulationTopologyKind;
  max_rounds: number;
  recommended_roles: SimulationCastMember[];
  is_builtin?: boolean;
}

export interface CustomAgent {
  project_id?: string;
  agent_id: string;
  is_default?: boolean;
  name: string;
  role_kind: SimulationRoleKind;
  avatar_color?: AgentAvatarColor;
  response_style?: AgentResponseStyle;
  entity_id: string;
  persona_prompt: string;
  soul_md?: string;
  soul_sections?: AgentSoulSections;
  model: string;
  provider_route: string;
  model_profile?: AgentModelProfile;
  context_policy?: AgentContextPolicy;
  group_policy?: AgentGroupPolicy;
  specialties?: string[];
  auto_participate?: boolean;
  approval_mode?: AgentApprovalMode;
  allowed_tools?: string[];
  enabled_skills?: string[];
  enabled_plugins?: string[];
  extensions_summary?: AgentExtensionsSummary;
  max_requests: number;
  max_output_tokens?: number | null;
  max_consecutive_turns?: number;
  run_deadline_seconds?: number | null;
  verifier_id?: string;
  enabled?: boolean;
  created_at: number;
  updated_at: number;
}

export const SIMULATIONS_CHANGED_EVENT = 'storyide:simulations-changed';

export function notifySimulationsChanged(): void {
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent(SIMULATIONS_CHANGED_EVENT));
  }
}

export interface GroupChatLiveProgress {
  run_id?: string;
  actor_id: string;
  name: string;
  role_kind: string;
  round_index: number;
  stage: 'thinking' | 'writing' | string;
  started_at: number;
  updated_at: number;
  partial_text: string;
}

export interface SimulationRoom {
  project_id: string;
  group_id: string;
  title: string;
  room_mode?: RoomMode;
  chapter_id: string;
  topology_kind: SimulationTopologyKind;
  max_rounds: number;
  scene_goal: string;
  director_rules: string;
  preset_id: string;
  cast: SimulationCastMember[];
  status: string;
  last_error: string;
  updated_at?: number;
  turn_seq?: number;
  group_status?: string;
  breaker_tripped_reason?: string;
  live_progress?: GroupChatLiveProgress | null;
  paused_actors?: string[];
}

export interface WorkspaceSummary {
  project_id: string;
  simulation_rooms_count: number;
  pending_blueprint_proposals_count: number;
  pending_canon_proposals_count: number;
  pending_proposals_total: number;
  proposals_available: boolean;
}

export interface GroupChatStagedProposal {
  type: string;
  target?: 'proposals' | 'blueprint' | string;
  status: 'staged' | 'denied' | 'failed' | string;
  proposal_id?: string;
  label?: string;
  reason?: string;
}

export interface SimulationStageEvent {
  key: string;
  revision: number;
  actor_id: string;
  visibility: 'public' | 'private' | 'coordinator_only';
  created_at: number;
  value: {
    actor_id?: string;
    name?: string;
    role_kind?: string;
    /** Author group chat events add a kind alongside the simulation's legacy events. */
    event_type?: string;
    author_kind?: 'author' | string;
    run_id?: string;
    message_id?: string;
    client_message_id?: string;
    pending_actor_ids?: string[];
    mention_actor_ids?: string[];
    handoff_to?: string[];
    handoff_task?: string;
    handoff_from?: string;
    staged_proposals?: GroupChatStagedProposal[];
    error?: string;
    round_index?: number;
    public_text?: string;
    monologue?: string;
    warnings?: string[];
    resource_warnings?: string[];
    causation_event_id?: string;
    visibility?: string;
  };
}

export interface SimulationConvergenceBeat {
  beat_id: string;
  beat_kind: 'opening' | 'conflict' | 'reveal' | 'hook';
  title: string;
  active_entity_id: string;
  subtext: string;
}

export interface SimulationConvergenceResponse {
  draft: {
    status: string;
    mode?: RoomMode | string;
    group_id: string;
    chapter_id: string;
    title: string;
    scene_goal: string;
    summary: string;
    scene_beats: SimulationConvergenceBeat[];
    action_items?: Array<{ item_id: string; owner: string; summary: string }>;
    resource_warnings: string[];
    cognition_hints: string[];
  };
  prose_prompt: string;
}

export type SimulationResult<T> =
  | { kind: 'ok'; value: T }
  | { kind: 'failed'; detail: string; status?: number };

function base(projectId: string): string {
  return `/api/projects/${encodeURIComponent(projectId)}/simulations`;
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<SimulationResult<T>> {
  try {
    const response = await fetch(url, {
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
      ...init,
    });
    if (!response.ok) {
      const text = await response.text().catch(() => '');
      return { kind: 'failed', detail: text || `HTTP ${response.status}`, status: response.status };
    }
    return { kind: 'ok', value: (await response.json()) as T };
  } catch (error) {
    return { kind: 'failed', detail: error instanceof Error ? error.message : 'network_error' };
  }
}

export function fetchSimulationPresets(projectId: string) {
  return requestJson<{ project_id: string; presets: SimulationPreset[] }>(`${base(projectId)}/presets`);
}

export function createSimulationPreset(
  projectId: string,
  payload: {
    title: string;
    description?: string;
    topology_kind: SimulationTopologyKind;
    max_rounds: number;
    recommended_roles: SimulationCastMember[];
  },
) {
  return requestJson<SimulationPreset>(`${base(projectId)}/presets`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function deleteSimulationPreset(projectId: string, presetId: string) {
  return requestJson<{ deleted: boolean; preset_id: string }>(
    `${base(projectId)}/presets/${encodeURIComponent(presetId)}`,
    { method: 'DELETE' },
  );
}

export function resetSimulationPresets(projectId: string) {
  return requestJson<{ project_id: string; presets: SimulationPreset[] }>(
    `${base(projectId)}/presets/reset`,
    { method: 'POST' },
  );
}

export function fetchAgentCapabilities(projectId: string) {
  return requestJson<AgentCapabilities>(`${base(projectId)}/capabilities`);
}

export function fetchCustomAgents(projectId: string) {
  return requestJson<{ project_id: string; default_agent?: CustomAgent; agents: CustomAgent[] }>(`${base(projectId)}/agents`);
}

export function fetchAgent(projectId: string, agentId: string) {
  return requestJson<CustomAgent>(`${base(projectId)}/agents/${encodeURIComponent(agentId)}`);
}

export function createCustomAgent(
  projectId: string,
  payload: {
    name: string;
    role_kind: SimulationRoleKind;
    avatar_color?: AgentAvatarColor;
    response_style?: AgentResponseStyle;
    entity_id?: string;
    persona_prompt?: string;
    soul_sections?: AgentSoulSections;
    model?: string;
    provider_route?: string;
    model_profile?: AgentModelProfile;
    context_policy?: AgentContextPolicy;
    group_policy?: AgentGroupPolicy;
    specialties?: string[];
    auto_participate?: boolean;
    approval_mode?: AgentApprovalMode;
    allowed_tools?: string[];
    enabled_skills?: string[];
    enabled_plugins?: string[];
    max_requests?: number;
    max_output_tokens?: number | null;
    max_consecutive_turns?: number;
    run_deadline_seconds?: number | null;
    verifier_id?: string;
    enabled?: boolean;
  },
) {
  return requestJson<CustomAgent>(`${base(projectId)}/agents`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function updateCustomAgent(
  projectId: string,
  agentId: string,
  payload: {
    name?: string;
    role_kind?: SimulationRoleKind;
    avatar_color?: AgentAvatarColor;
    response_style?: AgentResponseStyle;
    entity_id?: string;
    persona_prompt?: string;
    soul_md?: string;
    soul_sections?: AgentSoulSections;
    model?: string;
    provider_route?: string;
    model_profile?: AgentModelProfile;
    context_policy?: AgentContextPolicy;
    group_policy?: AgentGroupPolicy;
    specialties?: string[];
    auto_participate?: boolean;
    approval_mode?: AgentApprovalMode;
    allowed_tools?: string[];
    enabled_skills?: string[];
    enabled_plugins?: string[];
    max_requests?: number;
    max_output_tokens?: number | null;
    clear_max_output_tokens?: boolean;
    max_consecutive_turns?: number;
    run_deadline_seconds?: number | null;
    clear_run_deadline_seconds?: boolean;
    verifier_id?: string;
    enabled?: boolean;
  },
) {
  return requestJson<CustomAgent>(`${base(projectId)}/agents/${encodeURIComponent(agentId)}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

export interface AgentTestResponse {
  status: 'succeeded' | 'failed';
  code?: string;
  message?: string;
  provider?: string;
  model?: string;
  resolution_source?: string;
  fallback_used?: boolean;
  fallback_from?: string;
  latency_ms?: number;
  usage?: Record<string, unknown> | null;
  output_text: string;
  verifier_results: Array<{ id: string; label: string; passed: boolean; detail: string }>;
}

export function testAgent(projectId: string, agentId: string, prompt: string) {
  return requestJson<AgentTestResponse>(`${base(projectId)}/agents/${encodeURIComponent(agentId)}/test`, {
    method: 'POST',
    body: JSON.stringify({ prompt }),
  });
}

export function exportAgentConfig(
  projectId: string,
  agentId: string,
  options: { includeMemory?: boolean; includeSkills?: boolean } = {},
) {
  const qs = new URLSearchParams();
  if (options.includeMemory) qs.set('include_memory', 'true');
  if (options.includeSkills) qs.set('include_skills', 'true');
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  return requestJson<Record<string, unknown>>(
    `${base(projectId)}/agents/${encodeURIComponent(agentId)}/export${suffix}`,
  );
}

export function importAgentConfig(projectId: string, payload: Record<string, unknown>) {
  return requestJson<CustomAgent>(`${base(projectId)}/agents/import`, {
    method: 'POST',
    body: JSON.stringify({ payload }),
  });
}

export interface ProviderPoolItem {
  id: string;
  label: string;
  base_url: string;
  default_model: string;
  configured: boolean;
  has_api_key: boolean;
  disabled: boolean;
  is_project_default: boolean;
  is_global_default?: boolean;
  timeout_seconds?: number;
  reasoning_effort?: string;
  context_window?: number | null;
  context_window_source?: string;
  max_output_tokens?: number | null;
  endpoint_kind?: string;
}

export interface ProviderModelCatalogResponse {
  provider: string;
  status: string;
  code?: string;
  message?: string;
  models: string[];
  model_metadata?: Record<string, { context_window?: number | null; max_output_tokens?: number | null; context_window_source?: string }>;
  reasoning_effort_options_by_model?: Record<string, Array<{ value: string; label?: string }>>;
}

export interface ProvidersPoolResponse {
  project_id: string;
  default_provider: string;
  default_model: string;
  providers: ProviderPoolItem[];
}

export interface AgentEnvironmentInfo {
  project_id: string;
  agent_id: string;
  is_default: boolean;
  relative_path: string;
  absolute_path: string;
  soul_bytes: number;
  memory_files: number;
  memory_bytes: number;
  facts_count: number;
  private_skills_count: number;
  skills_files: number;
  skills_bytes: number;
  workspace_files: number;
  workspace_bytes: number;
  workspace_file_list?: Array<{ path: string; bytes: number }>;
  total_bytes: number;
}

export interface AgentFactItem {
  id: string;
  text: string;
  kind: string;
  created_at: number;
}

export interface AgentMemoryResponse {
  project_id: string;
  agent_id: string;
  working_md: string;
  facts: AgentFactItem[];
}

export interface AgentPrivateSkill {
  name: string;
  description?: string;
  source: 'agent';
  content: string;
  bytes: number;
}

export function fetchProvidersPool(projectId: string) {
  return requestJson<ProvidersPoolResponse>(`${base(projectId)}/providers`);
}

export function updateProviderPoolEntry(
  projectId: string,
  providerId: string,
  payload: {
    api_key?: string;
    base_url?: string;
    default_model?: string;
    disabled?: boolean;
    timeout_seconds?: number;
    reasoning_effort?: string;
    context_window?: number | null;
  },
) {
  return requestJson<ProvidersPoolResponse>(
    `${base(projectId)}/providers/${encodeURIComponent(providerId)}`,
    { method: 'PUT', body: JSON.stringify(payload) },
  );
}

export function clearProviderPoolKey(projectId: string, providerId: string) {
  return requestJson<ProvidersPoolResponse & { cleared: boolean }>(
    `${base(projectId)}/providers/${encodeURIComponent(providerId)}/key`,
    { method: 'DELETE' },
  );
}

export function fetchProviderPoolModels(
  projectId: string,
  providerId: string,
  payload: { base_url?: string; model?: string; api_key?: string; timeout_seconds?: number } = {},
) {
  return requestJson<ProviderModelCatalogResponse>(
    `${base(projectId)}/providers/${encodeURIComponent(providerId)}/models`,
    { method: 'POST', body: JSON.stringify(payload) },
  );
}

export function testProviderPoolEntry(
  projectId: string,
  providerId: string,
  payload: { model?: string; base_url?: string; api_key?: string; reasoning_effort?: string; timeout_seconds?: number } = {},
) {
  return requestJson<{ status: string; code?: string; message?: string; provider?: string; model?: string }>(
    `${base(projectId)}/providers/${encodeURIComponent(providerId)}/test`,
    { method: 'POST', body: JSON.stringify(payload) },
  );
}

export function fetchAgentEnvironment(projectId: string, agentId: string) {
  return requestJson<AgentEnvironmentInfo>(
    `${base(projectId)}/agents/${encodeURIComponent(agentId)}/environment`,
  );
}

export function previewAgentEnvironmentFile(projectId: string, agentId: string, relPath: string) {
  const encoded = relPath.split('/').map(encodeURIComponent).join('/');
  return requestJson<{ project_id: string; agent_id: string; path: string; content: string; bytes: number }>(
    `${base(projectId)}/agents/${encodeURIComponent(agentId)}/environment/files/${encoded}`,
  );
}

export interface AgentPromptPreviewSection {
  id: string;
  label: string;
  chars: number;
  tokens: number;
  content: string;
}

export interface AgentPromptPreviewResponse {
  project_id: string;
  agent_id: string;
  precedence: string;
  agent_overlay: string;
  full_prompt: string;
  char_count: number;
  estimated_tokens: number;
  sections: AgentPromptPreviewSection[];
}

export function fetchAgentPromptPreview(projectId: string, agentId: string) {
  return requestJson<AgentPromptPreviewResponse>(
    `${base(projectId)}/agents/${encodeURIComponent(agentId)}/prompt-preview`,
  );
}

export function resetAgentWorkspace(projectId: string, agentId: string) {
  return requestJson<AgentEnvironmentInfo>(
    `${base(projectId)}/agents/${encodeURIComponent(agentId)}/environment/reset-workspace`,
    { method: 'POST' },
  );
}

export function fetchAgentMemory(projectId: string, agentId: string) {
  return requestJson<AgentMemoryResponse>(
    `${base(projectId)}/agents/${encodeURIComponent(agentId)}/memory`,
  );
}

export function saveAgentWorkingMemory(projectId: string, agentId: string, working_md: string) {
  return requestJson<AgentMemoryResponse>(
    `${base(projectId)}/agents/${encodeURIComponent(agentId)}/memory`,
    { method: 'PUT', body: JSON.stringify({ working_md }) },
  );
}

export function addAgentFact(projectId: string, agentId: string, text: string, kind = 'constraint') {
  return requestJson<AgentFactItem>(
    `${base(projectId)}/agents/${encodeURIComponent(agentId)}/memory/facts`,
    { method: 'POST', body: JSON.stringify({ text, kind }) },
  );
}

export function deleteAgentFact(projectId: string, agentId: string, factId: string) {
  return requestJson<{ deleted: boolean; fact_id: string }>(
    `${base(projectId)}/agents/${encodeURIComponent(agentId)}/memory/facts/${encodeURIComponent(factId)}`,
    { method: 'DELETE' },
  );
}

export function clearAgentMemory(projectId: string, agentId: string) {
  return requestJson<AgentMemoryResponse>(
    `${base(projectId)}/agents/${encodeURIComponent(agentId)}/memory/clear`,
    { method: 'POST' },
  );
}

export function fetchAgentPrivateSkills(projectId: string, agentId: string) {
  return requestJson<{ project_id: string; agent_id: string; skills: AgentPrivateSkill[] }>(
    `${base(projectId)}/agents/${encodeURIComponent(agentId)}/skills`,
  );
}

export function saveAgentPrivateSkill(projectId: string, agentId: string, name: string, content: string) {
  return requestJson<AgentPrivateSkill>(
    `${base(projectId)}/agents/${encodeURIComponent(agentId)}/skills/${encodeURIComponent(name)}`,
    { method: 'PUT', body: JSON.stringify({ content }) },
  );
}

export function deleteAgentPrivateSkill(projectId: string, agentId: string, name: string) {
  return requestJson<{ deleted: boolean; name: string }>(
    `${base(projectId)}/agents/${encodeURIComponent(agentId)}/skills/${encodeURIComponent(name)}`,
    { method: 'DELETE' },
  );
}

export interface AgentExtensionSkillItem {
  name: string;
  description: string;
  source: 'builtin' | 'project' | string;
  category: string;
  enabled: boolean;
  installed_private: boolean;
}

export interface AgentExtensionPluginItem {
  id: string;
  name: string;
  version: string;
  publisher: string;
  permissions: string[];
  scope: 'global' | 'agent' | 'global+agent' | string;
  has_agent_tools: boolean;
  global_enabled: boolean;
  agent_enabled: boolean;
  effective_enabled: boolean;
}

export interface AgentExtensionsResponse {
  project_id: string;
  agent_id: string;
  is_default: boolean;
  skills_mode: 'all' | 'selected';
  enabled_skills: string[];
  disabled_skills: string[];
  expert_skills?: string[];
  plugins_mode: 'global' | 'selected';
  enabled_plugins: string[];
  disabled_plugins: string[];
  skills: AgentExtensionSkillItem[];
  private_skills: AgentPrivateSkill[];
  plugins: AgentExtensionPluginItem[];
}

export function fetchAgentExtensions(projectId: string, agentId: string) {
  return requestJson<AgentExtensionsResponse>(
    `${base(projectId)}/agents/${encodeURIComponent(agentId)}/extensions`,
  );
}

export async function saveAgentExtensions(
  projectId: string,
  agentId: string,
  patch: {
    skills_mode?: 'all' | 'selected';
    enabled_skills?: string[];
    disabled_skills?: string[];
    expert_skills?: string[];
    plugins_mode?: 'global' | 'selected';
    enabled_plugins?: string[];
    disabled_plugins?: string[];
  },
) {
  const result = await requestJson<AgentExtensionsResponse>(
    `${base(projectId)}/agents/${encodeURIComponent(agentId)}/extensions`,
    { method: 'PUT', body: JSON.stringify(patch) },
  );
  if (result.kind === 'failed' && result.detail.startsWith('{')) {
    try {
      const message = JSON.parse(result.detail)?.detail?.message;
      if (typeof message === 'string') return { kind: 'failed' as const, detail: message };
    } catch { /* Fall through to the original error for non-JSON replies. */ }
  }
  return result;
}

export function installAgentPrivateSkillCopy(projectId: string, agentId: string, skillName: string) {
  return requestJson<{ project_id: string; agent_id: string; skill: AgentPrivateSkill }>(
    `${base(projectId)}/agents/${encodeURIComponent(agentId)}/skills/${encodeURIComponent(skillName)}/install-private`,
    { method: 'POST' },
  );
}

export async function installAgentPrivateSkillArchive(
  projectId: string,
  agentId: string,
  file: File,
): Promise<SimulationResult<{ project_id: string; agent_id: string; skill: AgentPrivateSkill & { file_count?: number } }>> {
  const form = new FormData();
  form.append('file', file);
  try {
    const response = await fetch(
      `${base(projectId)}/agents/${encodeURIComponent(agentId)}/skills/install-archive`,
      { method: 'POST', credentials: 'same-origin', body: form },
    );
    if (!response.ok) {
      const text = await response.text().catch(() => '');
      return { kind: 'failed', detail: text || `HTTP ${response.status}` };
    }
    const value = (await response.json()) as {
      project_id: string;
      agent_id: string;
      skill: AgentPrivateSkill & { file_count?: number };
    };
    return { kind: 'ok', value };
  } catch {
    return { kind: 'failed', detail: 'network' };
  }
}

export function deleteCustomAgent(projectId: string, agentId: string) {
  return requestJson<{ deleted: boolean; agent_id: string }>(
    `${base(projectId)}/agents/${encodeURIComponent(agentId)}`,
    { method: 'DELETE' },
  );
}

export function deleteSimulationRoom(projectId: string, groupId: string) {
  return requestJson<{ deleted: boolean; group_id: string }>(
    `${base(projectId)}/${encodeURIComponent(groupId)}`,
    { method: 'DELETE' },
  );
}

export function fetchWorkspaceSummary(projectId: string) {
  return requestJson<WorkspaceSummary>(`${base(projectId)}/summary`);
}

export function fetchSimulationRooms(projectId: string) {
  return requestJson<{ project_id: string; rooms: SimulationRoom[] }>(base(projectId));
}

export function fetchSimulationRoom(projectId: string, groupId: string) {
  return requestJson<SimulationRoom>(`${base(projectId)}/${encodeURIComponent(groupId)}`);
}

export function createSimulationRoom(
  projectId: string,
  payload: {
    title: string;
    room_mode?: RoomMode;
    chapter_id?: string;
    topology_kind: SimulationTopologyKind;
    max_rounds: number;
    scene_goal?: string;
    director_rules?: string;
    preset_id?: string;
    cast: SimulationCastMember[];
  },
) {
  return requestJson<SimulationRoom>(base(projectId), {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function fetchSimulationEvents(projectId: string, groupId: string, includePrivate = false) {
  const qs = includePrivate ? '?include_private=true' : '';
  return requestJson<{ project_id: string; group_id: string; events: SimulationStageEvent[] }>(
    `${base(projectId)}/${encodeURIComponent(groupId)}/events${qs}`,
  );
}

export function stepSimulationRoom(projectId: string, groupId: string) {
  return requestJson<{
    status: string;
    error?: string;
    group_id: string;
    group_status?: string;
    public_text: string;
    turn_seq: number;
    breaker_tripped?: boolean;
    resource_warnings: string[];
  }>(`${base(projectId)}/${encodeURIComponent(groupId)}/step`, { method: 'POST' });
}

export function interjectSimulationRoom(projectId: string, groupId: string, text: string) {
  return requestJson<{ message_id: string; instruction_id: string }>(
    `${base(projectId)}/${encodeURIComponent(groupId)}/interject`,
    { method: 'POST', body: JSON.stringify({ text }) },
  );
}

export function pauseSimulationActor(projectId: string, groupId: string, actorId: string) {
  return requestJson<{ actor_id: string; changed: boolean }>(
    `${base(projectId)}/${encodeURIComponent(groupId)}/pause`,
    { method: 'POST', body: JSON.stringify({ actor_id: actorId }) },
  );
}

export function resumeSimulationActor(projectId: string, groupId: string, actorId: string) {
  return requestJson<{ actor_id: string; changed: boolean }>(
    `${base(projectId)}/${encodeURIComponent(groupId)}/resume`,
    { method: 'POST', body: JSON.stringify({ actor_id: actorId }) },
  );
}

export function rewindSimulationRoom(projectId: string, groupId: string, targetTurnSeq: number) {
  return requestJson<{ turn_seq: number; branch_epoch: number }>(
    `${base(projectId)}/${encodeURIComponent(groupId)}/rewind`,
    { method: 'POST', body: JSON.stringify({ target_turn_seq: targetTurnSeq }) },
  );
}

export function convergeSimulationRoom(projectId: string, groupId: string) {
  return requestJson<SimulationConvergenceResponse>(
    `${base(projectId)}/${encodeURIComponent(groupId)}/converge`,
    { method: 'POST' },
  );
}

export function updateSimulationRoom(
  projectId: string,
  groupId: string,
  payload: { title?: string; scene_goal?: string; director_rules?: string },
) {
  return requestJson<SimulationRoom>(
    `${base(projectId)}/${encodeURIComponent(groupId)}`,
    { method: 'PATCH', body: JSON.stringify(payload) },
  );
}

export function sendGroupChatMessage(
  projectId: string,
  groupId: string,
  payload: { text: string; mention_actor_ids?: string[]; client_message_id?: string },
) {
  return requestJson<{
    status: string;
    error?: string;
    group_id: string;
    run_id: string;
    message_id?: string;
    rounds: number;
    calls: number;
    quiet?: boolean;
    pending_actor_ids?: string[];
  }>(`${base(projectId)}/${encodeURIComponent(groupId)}/messages`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function retryGroupChatMessage(projectId: string, groupId: string) {
  return requestJson<{
    status: string;
    error?: string;
    group_id: string;
    run_id: string;
    rounds: number;
    calls: number;
    quiet?: boolean;
    pending_actor_ids?: string[];
  }>(`${base(projectId)}/${encodeURIComponent(groupId)}/messages/retry`, {
    method: 'POST',
  });
}

export function stopGroupChat(projectId: string, groupId: string) {
  return requestJson<{ cancelled: number; group_id: string; run_id?: string }>(
    `${base(projectId)}/${encodeURIComponent(groupId)}/stop`,
    { method: 'POST' },
  );
}

export function runSimulationRoom(projectId: string, groupId: string, maxSteps?: number) {
  return requestJson<{
    status: string;
    error?: string;
    group_id: string;
    run_id: string;
    steps_executed: number;
    turn_seq: number;
    breaker_tripped?: boolean;
    resource_warnings: string[];
  }>(`${base(projectId)}/${encodeURIComponent(groupId)}/run`, {
    method: 'POST',
    body: JSON.stringify(maxSteps ? { max_steps: maxSteps } : {}),
  });
}

export function proposeBlueprintFromConvergence(
  projectId: string,
  groupId: string,
  args: { chapter_id?: string; operation_id?: string } = {},
) {
  return requestJson<{
    group_id: string;
    chapter_id: string;
    scene_beats_added: number;
    proposal: { id: string; scope_key: string; status: string };
  }>(`${base(projectId)}/${encodeURIComponent(groupId)}/converge/propose-blueprint`, {
    method: 'POST',
    body: JSON.stringify(args),
  });
}

export async function runSimulationRoomStream(
  projectId: string,
  groupId: string,
  options: {
    maxSteps?: number;
    onStep?: (step: {
      step: number;
      limit: number;
      status: string;
      turn_seq?: number;
      breaker_tripped?: boolean;
      resource_warnings?: string[];
      error?: string;
    }) => void;
    signal?: AbortSignal;
  } = {},
): Promise<
  | {
      kind: 'ok';
      value: {
        status: string;
        error?: string;
        group_id: string;
        steps_executed: number;
        turn_seq: number;
        breaker_tripped?: boolean;
      };
    }
  | { kind: 'failed'; detail: string }
> {
  try {
    const response = await fetch(`${base(projectId)}/${encodeURIComponent(groupId)}/run/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(options.maxSteps ? { max_steps: options.maxSteps } : {}),
      signal: options.signal,
    });
    if (!response.ok || !response.body) {
      return { kind: 'failed', detail: `HTTP ${response.status}` };
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder('utf-8');
    let buffer = '';
    let finalResult: {
      status: string;
      error?: string;
      group_id: string;
      steps_executed: number;
      turn_seq: number;
      breaker_tripped?: boolean;
    } | null = null;
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split('\n\n');
      buffer = frames.pop() ?? '';
      for (const frame of frames) {
        let eventName = 'message';
        let dataLine = '';
        for (const line of frame.split('\n')) {
          if (line.startsWith('event:')) eventName = line.slice(6).trim();
          else if (line.startsWith('data:')) dataLine += line.slice(5).trim();
        }
        if (!dataLine) continue;
        try {
          const parsed = JSON.parse(dataLine) as Record<string, unknown>;
          if (eventName === 'step') {
            options.onStep?.(parsed as never);
          } else if (eventName === 'done') {
            finalResult = parsed as never;
          }
        } catch {
          // Ignore malformed keepalive frames
        }
      }
    }
    if (finalResult) return { kind: 'ok', value: finalResult };
    return {
      kind: 'ok',
      value: { status: 'completed', group_id: groupId, steps_executed: 0, turn_seq: 0 },
    };
  } catch (reason) {
    return { kind: 'failed', detail: reason instanceof Error ? reason.message : '流式推演连接中断' };
  }
}

export function cancelSimulationRoom(projectId: string, groupId: string) {
  return requestJson<{ cancelled: number; group_id: string; run_id?: string }>(
    `${base(projectId)}/${encodeURIComponent(groupId)}/cancel`,
    { method: 'POST' },
  );
}
