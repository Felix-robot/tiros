import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.json_limits import ClientJson


class AgentSessionCreate(BaseModel):
    title: str | None = Field(default=None, max_length=255)


class AgentSessionUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=255)


# The agent's look; the same lists as frontend/src/tiros/core/bot.tsx.
BotShape = Literal["spark", "clover", "blob", "pebble", "ghost", "cat", "cloud", "drop"]
BotColor = Literal[
    "cobalt", "lilac", "coral", "amber", "mint", "rose", "pearl", "graphite"
]
BotMaterial = Literal["fabric", "jelly", "soft"]
BotHat = Literal["none", "santa"]


class AgentLook(BaseModel):
    model_config = ConfigDict(extra="forbid")

    shape: BotShape = "spark"
    color: BotColor = "cobalt"
    material: BotMaterial = "fabric"
    hat: BotHat = "none"


class AgentPreferenceUpdate(BaseModel):
    """Fields left out stay as they are. ``agent_name`` / ``agent_look`` sent
    as null go back to the defaults."""

    communication_style: str | None = Field(default=None, max_length=600)
    use_memory: bool | None = None
    use_public_tags: bool | None = None
    agent_name: str | None = Field(default=None, max_length=20)
    agent_look: AgentLook | None = None

    @field_validator("agent_name")
    @classmethod
    def clean_agent_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("Agent name cannot contain control characters")
        return value or None


class AgentPreferencePublic(BaseModel):
    communication_style: str
    use_memory: bool
    use_public_tags: bool
    agent_name: str | None = None
    agent_look: AgentLook = Field(default_factory=AgentLook)
    version: int
    updated_at: datetime | None


class AgentSessionPublic(BaseModel):
    id: uuid.UUID
    status: str
    title: str | None
    summary: str | None
    created_at: datetime
    last_active_at: datetime
    version: int


class AgentMessageInput(BaseModel):
    client_message_id: uuid.UUID
    content: str = Field(min_length=1, max_length=10_000)


class AgentRunCreate(BaseModel):
    message: AgentMessageInput
    client_context: ClientJson = Field(default_factory=dict)


class AgentRunPublic(BaseModel):
    id: uuid.UUID
    session_id: uuid.UUID
    status: str
    waiting_reason: str | None
    current_step_no: int
    model_calls: int
    tool_calls: int
    input_tokens: int
    output_tokens: int
    estimated_cost: float
    max_total_tokens: int
    max_estimated_cost: float
    events_url: str
    created_at: datetime
    completed_at: datetime | None


class AgentMessagePublic(BaseModel):
    id: uuid.UUID
    session_id: uuid.UUID
    run_id: uuid.UUID | None
    client_message_id: uuid.UUID | None
    seq: int
    role: str
    content: str
    content_json: dict[str, Any]
    created_at: datetime


class ApprovalDecision(BaseModel):
    version: int
    reason: str | None = Field(default=None, max_length=500)


class AgentApprovalPublic(BaseModel):
    id: uuid.UUID
    run_id: uuid.UUID
    action_type: str
    display_summary: dict[str, Any]
    status: str
    expires_at: datetime
    version: int


class MemoryProposalPublic(BaseModel):
    id: uuid.UUID
    proposal_type: str
    content: dict[str, Any]
    confidence: float
    subject_type: str
    subject_id: uuid.UUID | None
    visibility_scope: str
    valid_from: datetime | None
    valid_until: datetime | None
    conflict_memory_ids: list[str]
    status: str
    created_at: datetime


class MemoryItemPublic(BaseModel):
    id: uuid.UUID
    memory_type: str
    subject_type: str
    subject_id: uuid.UUID | None
    content: dict[str, Any]
    confidence: float
    visibility_scope: str
    valid_from: datetime | None
    valid_until: datetime | None
    revoked_at: datetime | None
    created_at: datetime


class MemoryProposalCreate(BaseModel):
    memory_type: Literal["SEMANTIC", "EPISODIC", "RELATIONSHIP"]
    content: ClientJson
    source_type: str = Field(default="USER", max_length=32)
    source_id: uuid.UUID | None = None
    confidence: float = Field(default=1, ge=0, le=1)
    subject_type: str = Field(default="SELF", max_length=32)
    subject_id: uuid.UUID | None = None
    visibility_scope: Literal["PRIVATE", "OWNER_ONLY"] = "PRIVATE"
    valid_from: datetime | None = None
    valid_until: datetime | None = None


class MemoryExplanation(BaseModel):
    memory_id: uuid.UUID
    why_remembered: str
    source_type: str
    source_id: uuid.UUID | None
    confidence: float
    valid_from: datetime | None
    valid_until: datetime | None
    version: int


class MemoryCorrection(BaseModel):
    content: ClientJson
    valid_until: datetime | None = None


class ArtifactCreate(BaseModel):
    connection_id: uuid.UUID
    artifact_type: Literal[
        "INVITATION_POLISH",
        "MEETING_AGENDA",
        "MEETING_SUMMARY",
        "ACTION_ITEMS",
        "FOLLOWUP",
    ]
    notes: str | None = Field(default=None, max_length=20_000)


class ArtifactPublic(BaseModel):
    id: uuid.UUID
    connection_id: uuid.UUID | None
    artifact_type: str
    status: str
    content: dict[str, Any]
    evidence: list[dict[str, Any]]
    contains_contact_data: bool
    generator_version: str
    created_at: datetime
    confirmed_at: datetime | None


class OutcomeUpdate(BaseModel):
    outcome: Literal["SUCCESS", "PARTIAL", "NO_RESPONSE", "DECLINED", "OTHER"]
    notes: str | None = Field(default=None, max_length=5000)


class OutcomePublic(BaseModel):
    id: uuid.UUID
    connection_id: uuid.UUID
    status: str
    outcome: str | None
    notes: str | None
    due_at: datetime | None
    completed_at: datetime | None
    created_at: datetime


class AgentDefinitionCreate(BaseModel):
    version: str = Field(min_length=1, max_length=64)
    prompt_version: str = Field(min_length=1, max_length=64)
    model_settings: ClientJson = Field(default_factory=dict)
    policy_config: ClientJson = Field(default_factory=dict)


class AgentDefinitionEvaluationCreate(BaseModel):
    safety_passed: bool
    tool_accuracy: float = Field(ge=0, le=1)
    task_completion_rate: float = Field(ge=0, le=1)
    metrics: dict[str, Any] = Field(default_factory=dict)


class AgentDefinitionPublic(BaseModel):
    id: uuid.UUID
    name: str
    version: str
    status: str
    prompt_version: str
    tool_schema_hash: str
    model_settings: dict[str, Any]
    policy_config: dict[str, Any]
    created_at: datetime
    published_at: datetime | None


class AgentDefinitionEvaluationPublic(BaseModel):
    id: uuid.UUID
    definition_id: uuid.UUID
    suite_version: str
    safety_passed: bool
    tool_accuracy: float
    task_completion_rate: float
    metrics: dict[str, Any]
    passed: bool
    created_at: datetime


class ToolCallDecision(BaseModel):
    kind: Literal["tool_call"] = "tool_call"
    tool_name: str
    arguments: dict[str, Any]


class FinalDecision(BaseModel):
    kind: Literal["final"] = "final"
    message: str


AgentDecision = ToolCallDecision | FinalDecision


class ToolResult(BaseModel):
    ok: bool
    code: str
    data: dict[str, Any] = Field(default_factory=dict)
    model_visible_summary: str
    retryable: bool = False


class ProfilePatchArgs(BaseModel):
    headline: str | None = Field(default=None, max_length=255)
    bio: str | None = Field(default=None, max_length=5000)
    skills: list[str] | None = None
    location: str | None = Field(default=None, max_length=255)
    cards: dict[str, Any] | None = Field(
        default=None,
        description=(
            "个人主页三板块预填（以自然语言描述为主，只在用户确认保存后生效）："
            "doing{summary<=300字（自然描述正在做什么、擅长什么方向或经历）; "
            "可选补充 status: 探索方向|寻找想法|组建团队|已有项目, project<=30字, "
            "progress: 想法|验证中|开发中|已上线, role<=30字}；"
            "help_wanted{note<=300字（自然描述最近在找什么人、资源或帮助）; "
            "可选快捷标签 options: [找合伙人|招募成员|找用户|求建议|求资源]}；"
            "can_offer{summary<=300字（自然描述能给别人提供什么帮助、经验或资源）; "
            "可选补充 projects|competitions|internships|works: [{text, url?}] 各<=5条}"
        ),
    )
    tags: list[str] | None = Field(
        default=None,
        max_length=10,
        description="建议新增的标签（会加在用户已有标签后面，不会替换），最多 10 个",
    )


class WebSearchArgs(BaseModel):
    query: str = Field(
        min_length=1,
        max_length=80,
        description="要搜的关键词，只写那个梗/词/事件本身，例如「city不city」",
    )


class WebResearchArgs(BaseModel):
    question: str = Field(min_length=2, max_length=500, description="用户要查的问题")
    sub_questions: list[str] = Field(
        default_factory=list,
        max_length=3,
        description="拆成 1-3 个可搜索的子问题/检索词；简单问题可留空",
    )

    @field_validator("sub_questions")
    @classmethod
    def _limit_each(cls, values: list[str]) -> list[str]:
        return [value.strip()[:120] for value in values if value.strip()]


class FindPeopleArgs(BaseModel):
    query: str = Field(
        min_length=1, max_length=500, description="用户想找什么样的人，原话即可"
    )
    terms: list[str] | None = Field(
        default=None,
        max_length=16,
        description="可选：检索词（含同义词），不填按原话理解",
    )
    primary: list[str] | None = Field(default=None, max_length=16)
    intent_summary: str | None = Field(default=None, max_length=40)
    who: str | None = Field(default=None, max_length=24)


class CreateRequestDraftArgs(BaseModel):
    raw_text: str = Field(min_length=1, max_length=10_000)
    goal: str = Field(min_length=1, max_length=500)
    required_tags: list[str] = Field(default_factory=list)
    optional_tags: list[str] = Field(default_factory=list)
    visibility_scope: str = Field(default="PRIVATE", max_length=32)


class CreatePeopleSearchDraftArgs(BaseModel):
    community_id: uuid.UUID
    raw_text: str = Field(min_length=1, max_length=10_000)
    goal: str = Field(min_length=1, max_length=500)
    required_tags: list[str] = Field(default_factory=list)
    optional_tags: list[str] = Field(default_factory=list)


class RunPeopleSearchArgs(BaseModel):
    request_id: uuid.UUID


class CreateOfferDraftArgs(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=10_000)
    tags: list[str] = Field(default_factory=list)
    location: str | None = Field(default=None, max_length=255)
    remote_allowed: bool = True
    capacity: int = Field(default=1, ge=0)
    visibility_scope: str = Field(default="PRIVATE", max_length=32)


class PublishRequestArgs(BaseModel):
    request_id: uuid.UUID
    expected_version: int = Field(ge=1)


class RunMatchingArgs(BaseModel):
    request_id: uuid.UUID


class GetMatchResultsArgs(BaseModel):
    match_run_id: uuid.UUID
    limit: int = Field(default=10, ge=1, le=50)


class ExplainCandidateArgs(BaseModel):
    match_run_id: uuid.UUID
    candidate_id: uuid.UUID


class DraftInvitationArgs(BaseModel):
    request_id: uuid.UUID
    match_run_id: uuid.UUID
    candidate_id: uuid.UUID
    message: str | None = Field(default=None, max_length=5000)


class SendInvitationArgs(BaseModel):
    request_id: uuid.UUID
    match_run_id: uuid.UUID
    candidate_id: uuid.UUID
    initial_message: str = Field(min_length=1, max_length=5000)


class RefineMatchPreferencesArgs(BaseModel):
    request_id: uuid.UUID
    feedback: str = Field(min_length=1, max_length=2000)


class ApplyRequestPatchArgs(BaseModel):
    proposal_id: uuid.UUID


class SearchMyMemoriesArgs(BaseModel):
    query: str = Field(default="", max_length=1000)
    limit: int = Field(default=8, ge=1, le=20)


class ProposeMemoryChangesArgs(BaseModel):
    memory_type: Literal["SEMANTIC", "EPISODIC", "RELATIONSHIP"]
    content: dict[str, Any]
    confidence: float = Field(default=1, ge=0, le=1)
    valid_until: datetime | None = None


class DraftMeetingAgendaArgs(BaseModel):
    connection_id: uuid.UUID


class SummarizeConversationArgs(BaseModel):
    connection_id: uuid.UUID
    notes: str = Field(min_length=1, max_length=20_000)


class RecordOutcomeArgs(BaseModel):
    connection_id: uuid.UUID
    outcome: Literal["SUCCESS", "PARTIAL", "NO_RESPONSE", "DECLINED", "OTHER"]
    notes: str | None = Field(default=None, max_length=5000)


class EmptyArgs(BaseModel):
    pass
