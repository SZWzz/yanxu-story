"""Pydantic request schemas shared across the simulations HTTP router."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class CreateSimulationBody(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    room_mode: str = "simulation"
    chapter_id: str = ""
    source_sandbox_id: str = ""
    topology_kind: str = "router"
    max_rounds: int = 4
    scene_goal: str = ""
    director_rules: str = ""
    preset_id: str = ""
    cast: list[dict[str, Any]]
    initial_secrets: dict[str, str] = Field(default_factory=dict)


class InterjectBody(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)
    to_actor_ids: list[str] | None = None


class ActorControlBody(BaseModel):
    actor_id: str = Field(..., min_length=1, max_length=80)
    reason: str = ""


class RewindBody(BaseModel):
    target_turn_seq: int = Field(..., ge=0)


class UpdateRoomBody(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=160)
    scene_goal: str | None = Field(None, max_length=2000)
    director_rules: str | None = Field(None, max_length=2000)


class SendGroupChatMessageBody(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)
    mention_actor_ids: list[str] | None = None
    client_message_id: str | None = Field(None, max_length=120)


class RunSimulationBody(BaseModel):
    max_steps: int | None = Field(None, ge=1, le=48)


class CreateAgentBody(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    role_kind: str = "analyst"
    avatar_color: str = "accent"
    response_style: str = "default"
    entity_id: str = ""
    persona_prompt: str = ""
    model: str = ""
    provider_route: str = ""
    specialties: list[str] = Field(default_factory=list, max_length=16)
    auto_participate: bool = True
    approval_mode: str = "inherit"
    allowed_tools: list[str] = Field(default_factory=list)
    enabled_skills: list[str] = Field(default_factory=list)
    enabled_plugins: list[str] = Field(default_factory=list)
    max_requests: int = Field(8, ge=1, le=128)
    max_output_tokens: int | None = Field(None, ge=64, le=32768)
    max_consecutive_turns: int = Field(3, ge=1, le=16)
    run_deadline_seconds: int | None = Field(None, ge=5, le=600)
    verifier_id: str = ""
    enabled: bool = True
    model_profile: dict[str, Any] = Field(default_factory=dict)
    context_policy: dict[str, Any] = Field(default_factory=dict)
    group_policy: dict[str, Any] = Field(default_factory=dict)
    soul_sections: dict[str, Any] | None = None


class UpdateAgentBody(BaseModel):
    name: str | None = None
    role_kind: str | None = None
    avatar_color: str | None = None
    response_style: str | None = None
    entity_id: str | None = None
    persona_prompt: str | None = None
    soul_md: str | None = None
    soul_sections: dict[str, Any] | None = None
    model: str | None = None
    provider_route: str | None = None
    specialties: list[str] | None = Field(None, max_length=16)
    auto_participate: bool | None = None
    approval_mode: str | None = None
    allowed_tools: list[str] | None = None
    enabled_skills: list[str] | None = None
    enabled_plugins: list[str] | None = None
    max_requests: int | None = Field(None, ge=1, le=128)
    max_output_tokens: int | None = Field(None, ge=64, le=32768)
    clear_max_output_tokens: bool = False
    max_consecutive_turns: int | None = Field(None, ge=1, le=16)
    run_deadline_seconds: int | None = Field(None, ge=5, le=600)
    clear_run_deadline_seconds: bool = False
    verifier_id: str | None = None
    enabled: bool | None = None
    model_profile: dict[str, Any] | None = None
    context_policy: dict[str, Any] | None = None
    group_policy: dict[str, Any] | None = None


class ProviderPoolUpdateBody(BaseModel):
    api_key: str | None = None
    base_url: str | None = None
    default_model: str | None = None
    disabled: bool | None = None
    timeout_seconds: float | None = Field(None, ge=5.0, le=300.0)
    reasoning_effort: str | None = None
    # Missing leaves the stored limit alone. Explicit null removes the override.
    context_window: int | None = Field(None, ge=1024, strict=True)


class ProviderPoolModelsBody(BaseModel):
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None
    timeout_seconds: float | None = Field(None, ge=5.0, le=300.0)


class ProviderPoolTestBody(BaseModel):
    model: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    reasoning_effort: str | None = None
    timeout_seconds: float | None = Field(None, ge=5.0, le=300.0)


class AgentTestBody(BaseModel):
    prompt: str = Field("请用一句话介绍你的职责与当前设定。", min_length=1, max_length=2000)


class ImportAgentBody(BaseModel):
    payload: dict[str, Any]


class WorkingMemoryBody(BaseModel):
    working_md: str = Field(..., max_length=65536)


class AddFactBody(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000)
    kind: str = "constraint"


class PrivateSkillBody(BaseModel):
    content: str = Field("", max_length=32768)


class AgentExtensionsBody(BaseModel):
    skills_mode: str | None = None
    enabled_skills: list[str] | None = None
    disabled_skills: list[str] | None = None
    expert_skills: list[str] = Field(default_factory=list, max_length=2)
    plugins_mode: str | None = None
    enabled_plugins: list[str] | None = None
    disabled_plugins: list[str] | None = None


class CreatePresetBody(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    description: str = ""
    topology_kind: str = "router"
    max_rounds: int = Field(4, ge=1, le=16)
    recommended_roles: list[dict[str, Any]]
