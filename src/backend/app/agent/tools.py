import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from pydantic import BaseModel
from sqlmodel import Session, col, select

from app.agent.communication import (
    complete_outcome_followup,
    create_artifact,
    ensure_outcome_followup,
)
from app.agent.memory import propose_memory
from app.agent.models import (
    DemandRequest,
    MatchCandidate,
    MatchRun,
    MemoryItem,
    MemoryProposal,
    OutboxEvent,
    Profile,
    RequestPatchProposal,
    utc_now,
)
from app.agent.schemas import (
    ApplyRequestPatchArgs,
    CreateOfferDraftArgs,
    CreatePeopleSearchDraftArgs,
    CreateRequestDraftArgs,
    DraftInvitationArgs,
    DraftMeetingAgendaArgs,
    EmptyArgs,
    ExplainCandidateArgs,
    FindPeopleArgs,
    GetMatchResultsArgs,
    ProfilePatchArgs,
    ProposeMemoryChangesArgs,
    PublishRequestArgs,
    RecordOutcomeArgs,
    RefineMatchPreferencesArgs,
    RunMatchingArgs,
    RunPeopleSearchArgs,
    SearchMyMemoriesArgs,
    SendInvitationArgs,
    SummarizeConversationArgs,
    ToolResult,
    WebResearchArgs,
    WebSearchArgs,
)
from app.agent.sensitive import sensitive_kind
from app.community.policy import active_membership_for
from app.marketplace.schemas import OfferCreate
from app.marketplace.service import (
    DomainError,
    create_connection,
    create_offer,
    decide_request_patch,
    propose_request_patch,
    record_request_version,
    run_matching,
)

logger = logging.getLogger(__name__)


class ToolRisk(StrEnum):
    R0_READ_ONLY = "R0"
    R1_DRAFT = "R1"
    R2_SIDE_EFFECT = "R2"
    R3_PROHIBITED = "R3"


class ToolError(ValueError):
    pass


class ToolPermissionError(ToolError):
    pass


@dataclass(frozen=True)
class ToolContext:
    session: Session
    user_id: uuid.UUID
    agent_session_id: uuid.UUID
    run_id: uuid.UUID
    # Publishes a visible progress step (committed) for long read-only tools.
    progress: Callable[[str], None] | None = None


class AgentTool[ArgsT: BaseModel]:
    name: str
    version = "1"
    description: str
    risk_level: ToolRisk
    args_model: type[ArgsT]

    def execute(self, context: ToolContext, arguments: ArgsT) -> ToolResult:
        raise NotImplementedError

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.args_model.model_json_schema(),
            },
        }

    def approval_summary(self, arguments: ArgsT) -> dict[str, Any]:
        return {
            "summary": f"执行 {self.name}",
            "effects": ["该操作会修改业务状态"],
            "preview": arguments.model_dump(mode="json"),
        }


class GetMyProfileTool(AgentTool[EmptyArgs]):
    name = "get_my_profile"
    description = "读取当前用户自己的、已确认的个人画像。"
    risk_level = ToolRisk.R0_READ_ONLY
    args_model = EmptyArgs

    def execute(self, context: ToolContext, arguments: EmptyArgs) -> ToolResult:
        del arguments
        profile = context.session.exec(
            select(Profile).where(Profile.owner_id == context.user_id)
        ).first()
        data = (
            {
                "headline": profile.headline,
                "bio": profile.bio,
                "skills": profile.skills,
                "location": profile.location,
                "version": profile.version,
            }
            if profile
            else {"headline": None, "bio": None, "skills": [], "location": None}
        )
        # The user's own public page (编辑资料) is their data too: without it
        # Tiro said 「你还没有介绍」 to someone with a headline and bio there.
        data["public_page"] = _my_public_page(context.session, context.user_id)
        return ToolResult(
            ok=True,
            code="PROFILE_READ",
            data=data,
            model_visible_summary=f"当前画像：{data}",
        )


def _my_public_page(session: Session, user_id: uuid.UUID) -> dict[str, Any] | None:
    from app.content.profiles import PublicProfile, PublicProfileTag
    from app.models import User

    page = session.exec(select(PublicProfile).where(PublicProfile.user_id == user_id)).first()
    user = session.get(User, user_id)
    if page is None:
        name = (user.full_name or "").strip() if user else ""
        return {"name": name} if name else None
    tags = session.exec(
        select(PublicProfileTag.text).where(PublicProfileTag.user_id == user_id)
    ).all()
    return {
        "name": page.display_name or (user.full_name if user else None),
        "headline": page.headline or None,
        "bio": page.bio or None,
        "school": page.institution or None,
        "tags": list(tags),
    }


PREFILL_HINT = "根据你和 Tiro 的对话预填了内容，保存后才会生效"
SENSITIVE_DROPPED_SUMMARY = (
    "这条内容含有敏感个人信息（证件号、银行卡号、电话、健康、宗教、性取向、"
    "政治面貌或详细住址），按规定不保存。不要再提议保存这类信息。"
)


def drop_if_sensitive(
    context: ToolContext, tool: str, content: Any
) -> ToolResult | None:
    """Refuse a proposal that carries sensitive personal information.

    Logged at info level with the kind only, never the text."""

    kind = sensitive_kind(content)
    if kind is None:
        return None
    logger.info(
        "Dropped %s proposal containing sensitive personal information (%s)",
        tool,
        kind,
        extra={"run_id": str(context.run_id), "kind": kind},
    )
    return ToolResult(
        ok=False,
        code="SENSITIVE_INFO_DROPPED",
        data={"kind": kind},
        model_visible_summary=SENSITIVE_DROPPED_SUMMARY,
        retryable=False,
    )


class ProposeProfilePatchTool(AgentTool[ProfilePatchArgs]):
    name = "propose_profile_patch"
    description = "提出个人画像修改建议；只创建待用户确认的建议，不直接改画像。"
    risk_level = ToolRisk.R1_DRAFT
    args_model = ProfilePatchArgs

    def execute(self, context: ToolContext, arguments: ProfilePatchArgs) -> ToolResult:
        from pydantic import ValidationError

        from app.persona.service import apply_profile_proposal

        patch = arguments.model_dump(exclude_none=True, mode="json")
        dropped = drop_if_sensitive(context, self.name, patch)
        if dropped is not None:
            return dropped
        try:
            # Dry-run on a scratch profile so an invalid prefill is reported to
            # the model instead of failing when the user presses save.
            apply_profile_proposal(Profile(owner_id=context.user_id), patch)
        except (ValidationError, ValueError) as exc:
            return ToolResult(
                ok=False,
                code="PROFILE_PATCH_INVALID",
                data={},
                model_visible_summary=f"预填内容不符合规则，请修正后重试：{exc}"[:800],
                retryable=True,
            )
        proposal = MemoryProposal(
            owner_id=context.user_id,
            session_id=context.agent_session_id,
            run_id=context.run_id,
            proposal_type="PROFILE_PATCH",
            content=patch,
            confidence=1,
        )
        context.session.add(proposal)
        context.session.flush()
        return ToolResult(
            ok=True,
            code="PROFILE_PATCH_PROPOSED",
            data={"proposal_id": str(proposal.id), "hint": PREFILL_HINT},
            model_visible_summary=(
                f"已创建预填建议，尚未生效。回复时告诉用户：「{PREFILL_HINT}」"
            ),
        )


class FindPeopleTool(AgentTool[FindPeopleArgs]):
    name = "find_people"
    description = (
        "按用户的话立刻找人：只在当前用户能看到的人里找（公开且允许搜索和推荐的主页、"
        "同社群成员发布的社群名片），返回候选和匹配理由。只读，不发布、不联系任何人。"
    )
    risk_level = ToolRisk.R0_READ_ONLY
    args_model = FindPeopleArgs

    def execute(self, context: ToolContext, arguments: FindPeopleArgs) -> ToolResult:
        from app.agent.people_finder import find_people

        understanding = (
            {
                "terms": arguments.terms,
                "primary": arguments.primary or [],
                "intent_summary": arguments.intent_summary or "",
                "who": arguments.who or "",
            }
            if arguments.terms
            else None
        )
        from app.billing.service import user_limits

        result = find_people(
            context.session,
            user_id=context.user_id,
            query=arguments.query,
            limit=user_limits(context.session, context.user_id).people_results,
            understanding=understanding,
        )
        names = "、".join(item["name"] for item in result["candidates"])
        return ToolResult(
            ok=True,
            code="PEOPLE_FOUND",
            data={"people_search": result},
            model_visible_summary=(
                f"找到 {result['count']} 位候选：{names}"
                if result["count"]
                else "没有找到匹配的人。"
            ),
        )


class CreateRequestDraftTool(AgentTool[CreateRequestDraftArgs]):
    name = "create_request_draft"
    description = "根据用户表达创建私有需求草稿，不公开、不进入匹配索引。"
    risk_level = ToolRisk.R1_DRAFT
    args_model = CreateRequestDraftArgs

    def execute(
        self, context: ToolContext, arguments: CreateRequestDraftArgs
    ) -> ToolResult:
        request = DemandRequest(
            owner_id=context.user_id,
            raw_text=arguments.raw_text,
            goal=arguments.goal,
            required_tags=arguments.required_tags,
            optional_tags=arguments.optional_tags,
            visibility_scope=arguments.visibility_scope,
            status="DRAFT",
            structured_data=arguments.model_dump(mode="json"),
        )
        context.session.add(request)
        context.session.flush()
        record_request_version(context.session, request, "AGENT_CREATED")
        return ToolResult(
            ok=True,
            code="REQUEST_DRAFT_CREATED",
            data={
                "request_id": str(request.id),
                "status": request.status,
                "version": request.version,
            },
            model_visible_summary="需求草稿已创建，发布前需要你的明确确认。",
        )


class CreatePeopleSearchDraftTool(AgentTool[CreatePeopleSearchDraftArgs]):
    name = "create_people_search_draft"
    description = "在当前社群内创建私有找人草稿；不会公开广播，也不会跨社群检索。"
    risk_level = ToolRisk.R1_DRAFT
    args_model = CreatePeopleSearchDraftArgs

    def execute(
        self, context: ToolContext, arguments: CreatePeopleSearchDraftArgs
    ) -> ToolResult:
        if not active_membership_for(
            context.session, arguments.community_id, context.user_id
        ):
            raise ToolPermissionError("Community not found")
        request = DemandRequest(
            owner_id=context.user_id,
            community_id=arguments.community_id,
            request_type="PERSON",
            execution_scope="PRIVATE_SEARCH",
            intent_version="intent-v2",
            raw_text=arguments.raw_text,
            goal=arguments.goal,
            required_tags=arguments.required_tags,
            optional_tags=arguments.optional_tags,
            visibility_scope="PRIVATE",
            status="DRAFT",
            structured_data=arguments.model_dump(mode="json"),
        )
        context.session.add(request)
        context.session.flush()
        record_request_version(context.session, request, "AGENT_CREATED")
        return ToolResult(
            ok=True,
            code="PEOPLE_SEARCH_DRAFT_CREATED",
            data={
                "request_id": str(request.id),
                "community_id": str(request.community_id),
                "status": request.status,
                "version": request.version,
            },
            model_visible_summary="已创建仅在当前社群内生效的私有找人任务。",
        )


class RunPeopleSearchTool(AgentTool[RunPeopleSearchArgs]):
    name = "run_people_search"
    description = "执行当前用户的社群内私有找人任务；权限过滤先于召回和排序。"
    risk_level = ToolRisk.R1_DRAFT
    args_model = RunPeopleSearchArgs

    def execute(
        self, context: ToolContext, arguments: RunPeopleSearchArgs
    ) -> ToolResult:
        request = context.session.get(DemandRequest, arguments.request_id)
        if (
            not request
            or request.owner_id != context.user_id
            or request.request_type != "PERSON"
            or request.execution_scope != "PRIVATE_SEARCH"
            or not request.community_id
            or not active_membership_for(
                context.session, request.community_id, context.user_id
            )
        ):
            raise ToolPermissionError("People search not found")
        if request.status == "DRAFT":
            request.status = "OPEN"
            request.confirmed_at = utc_now()
            request.updated_at = utc_now()
            request.version += 1
            context.session.add(request)
            record_request_version(context.session, request, "PRIVATE_SEARCH_OPENED")
            context.session.add(
                OutboxEvent(
                    aggregate_type="demand_request",
                    aggregate_id=request.id,
                    event_type="people_search.opened",
                    payload={
                        "request_id": str(request.id),
                        "community_id": str(request.community_id),
                        "version": request.version,
                    },
                )
            )
        elif request.status != "OPEN":
            raise ToolError(f"People search in state {request.status} cannot be run")
        try:
            run, _ = run_matching(
                context.session,
                request_id=request.id,
                owner_id=context.user_id,
                idempotency_key=f"agent:{context.run_id}:people-search:{request.id}",
            )
        except DomainError as error:
            raise ToolError(error.message)
        return ToolResult(
            ok=True,
            code="MATCH_RUN_COMPLETED",
            data={
                "match_run_id": str(run.id),
                "status": run.status,
                "candidate_count": run.candidate_count,
            },
            model_visible_summary=(
                f"社群内私有找人已完成，共有 {run.candidate_count} 个候选。"
            ),
        )


class CreateOfferDraftTool(AgentTool[CreateOfferDraftArgs]):
    name = "create_offer_draft"
    description = "创建当前用户私有的能力供给草稿，不会自动公开。"
    risk_level = ToolRisk.R1_DRAFT
    args_model = CreateOfferDraftArgs

    def execute(
        self, context: ToolContext, arguments: CreateOfferDraftArgs
    ) -> ToolResult:
        try:
            offer, _ = create_offer(
                context.session,
                context.user_id,
                OfferCreate(**arguments.model_dump()),
                f"agent:{context.run_id}:offer-draft",
            )
        except DomainError as error:
            raise ToolError(error.message)
        return ToolResult(
            ok=True,
            code="OFFER_DRAFT_CREATED",
            data={
                "offer_id": str(offer.id),
                "status": offer.status,
                "version": offer.version,
            },
            model_visible_summary="供给草稿已创建，激活前不会进入匹配。",
        )


class PublishRequestTool(AgentTool[PublishRequestArgs]):
    name = "publish_request"
    description = "发布属于当前用户的需求草稿，使其可以进入后续匹配流程。"
    risk_level = ToolRisk.R2_SIDE_EFFECT
    args_model = PublishRequestArgs

    def execute(
        self, context: ToolContext, arguments: PublishRequestArgs
    ) -> ToolResult:
        request = context.session.get(DemandRequest, arguments.request_id)
        if not request or request.owner_id != context.user_id:
            raise ToolPermissionError("Request not found or not owned by current user")
        if request.version != arguments.expected_version:
            raise ToolError("Request changed after approval was requested")
        if request.status == "OPEN":
            return ToolResult(
                ok=True,
                code="REQUEST_PUBLISHED",
                data={"request_id": str(request.id), "status": request.status},
                model_visible_summary="需求此前已经发布。",
            )
        if request.status != "DRAFT":
            raise ToolError(f"Request in state {request.status} cannot be published")
        from app.billing.service import BillingError, check_open_needs

        try:
            check_open_needs(context.session, context.user_id)
        except BillingError as error:
            return ToolResult(
                ok=False,
                code=error.code,
                data={"request_id": str(request.id), "status": request.status},
                model_visible_summary=f"没有发布：{error.message}。照这句话告诉用户。",
            )
        request.status = "OPEN"
        request.confirmed_at = utc_now()
        request.updated_at = utc_now()
        request.version += 1
        context.session.add(request)
        record_request_version(context.session, request, "AGENT_PUBLISHED")
        context.session.add(
            OutboxEvent(
                aggregate_type="demand_request",
                aggregate_id=request.id,
                event_type="REQUEST_PUBLISHED",
                payload={"request_id": str(request.id), "version": request.version},
            )
        )
        return ToolResult(
            ok=True,
            code="REQUEST_PUBLISHED",
            data={"request_id": str(request.id), "status": request.status},
            model_visible_summary="需求已经发布。",
        )

    def approval_summary(self, arguments: PublishRequestArgs) -> dict[str, Any]:
        return {
            "summary": "发布当前需求草稿",
            "effects": ["需求状态将变为 OPEN", "需求可进入后续匹配流程"],
            "preview": {
                "request_id": str(arguments.request_id),
                "expected_version": arguments.expected_version,
            },
        }


def _owned_match_run(context: ToolContext, match_run_id: uuid.UUID) -> MatchRun:
    run = context.session.get(MatchRun, match_run_id)
    if not run or run.owner_id != context.user_id:
        raise ToolPermissionError("Match run not found")
    return run


def _owned_candidate(
    context: ToolContext, match_run_id: uuid.UUID, candidate_id: uuid.UUID
) -> MatchCandidate:
    _owned_match_run(context, match_run_id)
    candidate = context.session.get(MatchCandidate, candidate_id)
    if not candidate or candidate.match_run_id != match_run_id:
        raise ToolPermissionError("Match candidate not found")
    return candidate


class RunMatchingTool(AgentTool[RunMatchingArgs]):
    name = "run_matching"
    description = "对当前用户已发布的需求执行确定性的本地权限过滤、召回和排序。"
    risk_level = ToolRisk.R1_DRAFT
    args_model = RunMatchingArgs

    def execute(self, context: ToolContext, arguments: RunMatchingArgs) -> ToolResult:
        try:
            run, _ = run_matching(
                context.session,
                request_id=arguments.request_id,
                owner_id=context.user_id,
                idempotency_key=f"agent:{context.run_id}:match:{arguments.request_id}",
            )
        except DomainError as error:
            raise ToolError(error.message)
        return ToolResult(
            ok=True,
            code="MATCH_RUN_COMPLETED",
            data={
                "match_run_id": str(run.id),
                "status": run.status,
                "candidate_count": run.candidate_count,
            },
            model_visible_summary=f"本地匹配已完成，共有 {run.candidate_count} 个候选。",
        )


class GetMatchResultsTool(AgentTool[GetMatchResultsArgs]):
    name = "get_match_results"
    description = "读取当前用户某次匹配运行保存的授权候选快照。"
    risk_level = ToolRisk.R0_READ_ONLY
    args_model = GetMatchResultsArgs

    def execute(
        self, context: ToolContext, arguments: GetMatchResultsArgs
    ) -> ToolResult:
        run = _owned_match_run(context, arguments.match_run_id)
        candidates = context.session.exec(
            select(MatchCandidate)
            .where(MatchCandidate.match_run_id == run.id)
            .order_by(col(MatchCandidate.rank))
            .limit(arguments.limit)
        ).all()
        items = [
            {
                "candidate_id": str(candidate.id),
                "rank": candidate.rank,
                "title": candidate.evidence_snapshot["title"],
                "tags": candidate.evidence_snapshot.get("tags", []),
                "reasons": candidate.reasons,
            }
            for candidate in candidates
        ]
        return ToolResult(
            ok=True,
            code="MATCH_RESULTS_READ",
            data={"match_run_id": str(run.id), "items": items},
            model_visible_summary=f"读取了 {len(items)} 个已授权候选。",
        )


class ExplainCandidateTool(AgentTool[ExplainCandidateArgs]):
    name = "explain_candidate"
    description = "仅使用已保存的授权证据和模板理由解释候选，不生成新事实。"
    risk_level = ToolRisk.R0_READ_ONLY
    args_model = ExplainCandidateArgs

    def execute(
        self, context: ToolContext, arguments: ExplainCandidateArgs
    ) -> ToolResult:
        candidate = _owned_candidate(
            context, arguments.match_run_id, arguments.candidate_id
        )
        evidence = candidate.evidence_snapshot
        data = {
            "candidate_id": str(candidate.id),
            "title": evidence["title"],
            "tags": evidence.get("tags", []),
            "location": evidence.get("location"),
            "reasons": candidate.reasons,
        }
        explanation = "；".join(reason["text"] for reason in candidate.reasons)
        return ToolResult(
            ok=True,
            code="CANDIDATE_EXPLAINED",
            data=data,
            model_visible_summary=explanation or "该候选来自已授权的匹配结果。",
        )


class DraftInvitationTool(AgentTool[DraftInvitationArgs]):
    name = "draft_invitation"
    description = "基于已授权候选证据生成邀请草稿，不发送邀请。"
    risk_level = ToolRisk.R1_DRAFT
    args_model = DraftInvitationArgs

    def execute(
        self, context: ToolContext, arguments: DraftInvitationArgs
    ) -> ToolResult:
        candidate = _owned_candidate(
            context, arguments.match_run_id, arguments.candidate_id
        )
        evidence = candidate.evidence_snapshot
        message = (
            arguments.message or f"你好，想和你聊聊你提供的“{evidence['title']}”。"
        )
        return ToolResult(
            ok=True,
            code="INVITATION_DRAFTED",
            data={
                "request_id": str(arguments.request_id),
                "match_run_id": str(arguments.match_run_id),
                "candidate_id": str(candidate.id),
                "message": message,
            },
            model_visible_summary="邀请草稿已生成，尚未发送。",
        )


class SendInvitationTool(AgentTool[SendInvitationArgs]):
    name = "send_invitation"
    description = "向已匹配候选发送邀请；执行前必须逐次审批并重新检查权限。"
    risk_level = ToolRisk.R2_SIDE_EFFECT
    args_model = SendInvitationArgs

    def execute(
        self, context: ToolContext, arguments: SendInvitationArgs
    ) -> ToolResult:
        try:
            connection, _ = create_connection(
                context.session,
                requester_id=context.user_id,
                request_id=arguments.request_id,
                match_run_id=arguments.match_run_id,
                candidate_id=arguments.candidate_id,
                initial_message=arguments.initial_message,
                idempotency_key=f"agent:{context.run_id}:invite:{arguments.candidate_id}",
            )
        except DomainError as error:
            raise ToolError(error.message)
        return ToolResult(
            ok=True,
            code="INVITATION_SENT",
            data={"connection_id": str(connection.id), "status": connection.status},
            model_visible_summary="邀请已经发送。",
        )

    def approval_summary(self, arguments: SendInvitationArgs) -> dict[str, Any]:
        return {
            "summary": "向匹配候选发送邀请",
            "effects": ["将创建一条真人连接邀请", "执行时会再次检查权限和容量"],
            "preview": {
                "request_id": str(arguments.request_id),
                "candidate_id": str(arguments.candidate_id),
                "initial_message": arguments.initial_message,
            },
        }


class RefineMatchPreferencesTool(AgentTool[RefineMatchPreferencesArgs]):
    name = "refine_match_preferences"
    description = "把自然语言匹配反馈转成待确认的需求补丁，不直接修改需求。"
    risk_level = ToolRisk.R1_DRAFT
    args_model = RefineMatchPreferencesArgs

    def execute(
        self, context: ToolContext, arguments: RefineMatchPreferencesArgs
    ) -> ToolResult:
        request = context.session.get(DemandRequest, arguments.request_id)
        if not request or request.owner_id != context.user_id:
            raise ToolPermissionError("Request not found")
        try:
            proposal = propose_request_patch(
                context.session,
                request=request,
                owner_id=context.user_id,
                feedback=arguments.feedback,
            )
        except DomainError as error:
            raise ToolError(error.message)
        return ToolResult(
            ok=True,
            code="REQUEST_PATCH_PROPOSED",
            data={"proposal_id": str(proposal.id), "patch": proposal.patch},
            model_visible_summary="已生成需求调整建议，确认后会创建新版本并重新匹配。",
        )


class ApplyRequestPatchTool(AgentTool[ApplyRequestPatchArgs]):
    name = "apply_request_patch"
    description = "确认并应用需求调整建议，创建新版本和新的匹配运行。"
    risk_level = ToolRisk.R2_SIDE_EFFECT
    args_model = ApplyRequestPatchArgs

    def execute(
        self, context: ToolContext, arguments: ApplyRequestPatchArgs
    ) -> ToolResult:
        proposal = context.session.get(RequestPatchProposal, arguments.proposal_id)
        if not proposal or proposal.owner_id != context.user_id:
            raise ToolPermissionError("Request patch not found")
        try:
            request, match_run = decide_request_patch(
                context.session,
                proposal=proposal,
                owner_id=context.user_id,
                approved=True,
            )
        except DomainError as error:
            raise ToolError(error.message)
        if not request or not match_run:
            raise ToolError("Request patch was not applied")
        return ToolResult(
            ok=True,
            code="REQUEST_PATCH_APPLIED",
            data={
                "request_id": str(request.id),
                "request_version": request.version,
                "match_run_id": str(match_run.id),
            },
            model_visible_summary="需求偏好已更新为新版本，并完成了新一轮匹配。",
        )

    def approval_summary(self, arguments: ApplyRequestPatchArgs) -> dict[str, Any]:
        return {
            "summary": "应用对话式需求调整并重新匹配",
            "effects": ["需求版本将递增", "将创建新的 Match Run"],
            "preview": {"proposal_id": str(arguments.proposal_id)},
        }


class SearchMyMemoriesTool(AgentTool[SearchMyMemoriesArgs]):
    name = "search_my_memories"
    description = "搜索当前用户已确认、未过期且未撤回的长期记忆。"
    risk_level = ToolRisk.R0_READ_ONLY
    args_model = SearchMyMemoriesArgs

    def execute(
        self, context: ToolContext, arguments: SearchMyMemoriesArgs
    ) -> ToolResult:
        memories = context.session.exec(
            select(MemoryItem)
            .where(
                MemoryItem.owner_id == context.user_id,
                MemoryItem.confirmation_status == "CONFIRMED",
                col(MemoryItem.revoked_at).is_(None),
            )
            .order_by(col(MemoryItem.created_at).desc())
        ).all()
        query = arguments.query.casefold()
        now = utc_now()
        visible = [
            memory
            for memory in memories
            if (memory.valid_from is None or memory.valid_from <= now)
            and (memory.valid_until is None or memory.valid_until > now)
            and (
                not query
                or query in str(memory.content).casefold()
                or any(
                    token in str(memory.content).casefold() for token in query.split()
                )
            )
        ][: arguments.limit]
        data = {
            "items": [
                {
                    "memory_id": str(memory.id),
                    "memory_type": memory.memory_type,
                    "content": memory.content,
                    "source_type": memory.source_type,
                }
                for memory in visible
            ]
        }
        return ToolResult(
            ok=True,
            code="MEMORIES_READ",
            data=data,
            model_visible_summary=f"读取了 {len(visible)} 条已确认记忆。",
        )


class ProposeMemoryChangesTool(AgentTool[ProposeMemoryChangesArgs]):
    name = "propose_memory_changes"
    description = "提出长期记忆建议；只有用户确认后才会成为有效记忆。"
    risk_level = ToolRisk.R1_DRAFT
    args_model = ProposeMemoryChangesArgs

    def execute(
        self, context: ToolContext, arguments: ProposeMemoryChangesArgs
    ) -> ToolResult:
        dropped = drop_if_sensitive(context, self.name, arguments.content)
        if dropped is not None:
            return dropped
        proposal = propose_memory(
            context.session,
            owner_id=context.user_id,
            memory_type=arguments.memory_type,
            content=arguments.content,
            source_type="AGENT_RUN",
            source_id=context.run_id,
            confidence=arguments.confidence,
            valid_until=arguments.valid_until,
            session_id=context.agent_session_id,
            run_id=context.run_id,
        )
        return ToolResult(
            ok=True,
            code="MEMORY_CHANGES_PROPOSED",
            data={
                "proposal_id": str(proposal.id),
                "conflict_memory_ids": proposal.conflict_memory_ids,
            },
            model_visible_summary="长期记忆建议已创建，尚未生效。",
        )


class DraftMeetingAgendaTool(AgentTool[DraftMeetingAgendaArgs]):
    name = "draft_meeting_agenda"
    description = "仅依据已授权的 Connection 和候选快照起草会谈提纲。"
    risk_level = ToolRisk.R1_DRAFT
    args_model = DraftMeetingAgendaArgs

    def execute(
        self, context: ToolContext, arguments: DraftMeetingAgendaArgs
    ) -> ToolResult:
        artifact = create_artifact(
            context.session,
            owner_id=context.user_id,
            connection_id=arguments.connection_id,
            artifact_type="MEETING_AGENDA",
        )
        return ToolResult(
            ok=True,
            code="MEETING_AGENDA_DRAFTED",
            data={"artifact_id": str(artifact.id), "content": artifact.content},
            model_visible_summary="会谈提纲草稿已生成。",
        )


class SummarizeConversationTool(AgentTool[SummarizeConversationArgs]):
    name = "summarize_conversation"
    description = "根据用户提供的会谈笔记生成总结和行动项草稿。"
    risk_level = ToolRisk.R1_DRAFT
    args_model = SummarizeConversationArgs

    def execute(
        self, context: ToolContext, arguments: SummarizeConversationArgs
    ) -> ToolResult:
        summary = create_artifact(
            context.session,
            owner_id=context.user_id,
            connection_id=arguments.connection_id,
            artifact_type="MEETING_SUMMARY",
            notes=arguments.notes,
        )
        actions = create_artifact(
            context.session,
            owner_id=context.user_id,
            connection_id=arguments.connection_id,
            artifact_type="ACTION_ITEMS",
            notes=arguments.notes,
        )
        return ToolResult(
            ok=True,
            code="CONVERSATION_SUMMARIZED",
            data={
                "summary_artifact_id": str(summary.id),
                "action_items_artifact_id": str(actions.id),
            },
            model_visible_summary="会后总结和行动项草稿已生成。",
        )


class RecordOutcomeTool(AgentTool[RecordOutcomeArgs]):
    name = "record_outcome"
    description = "记录当前用户对一次真人连接结果的回访。"
    risk_level = ToolRisk.R1_DRAFT
    args_model = RecordOutcomeArgs

    def execute(self, context: ToolContext, arguments: RecordOutcomeArgs) -> ToolResult:
        followup = ensure_outcome_followup(
            context.session,
            connection_id=arguments.connection_id,
            owner_id=context.user_id,
        )
        complete_outcome_followup(
            context.session,
            followup=followup,
            owner_id=context.user_id,
            outcome=arguments.outcome,
            notes=arguments.notes,
        )
        return ToolResult(
            ok=True,
            code="OUTCOME_RECORDED",
            data={"outcome_followup_id": str(followup.id)},
            model_visible_summary="连接结果已记录。",
        )


class WebResearchTool(AgentTool[WebResearchArgs]):
    """Search the public web and read pages (智能检索).

    One call is one charged search. Failures come back as ``ok=False`` with a
    status so the run finishes with the right card instead of crashing.
    """

    name = "web_research"
    description = (
        "联网检索公开网页并读取内容，用于回答需要最新或外部资料的问题"
        "（政策、比赛、竞品、行业数据等）。每次调用消耗 1 次当日检索额度；"
        "如果对话里已有检索结果能回答追问，不要再调用。"
    )
    risk_level = ToolRisk.R0_READ_ONLY
    args_model = WebResearchArgs

    def execute(self, context: ToolContext, arguments: WebResearchArgs) -> ToolResult:
        from app.research.service import run_web_research

        outcome = run_web_research(
            context.session,
            user_id=context.user_id,
            run_id=context.run_id,
            question=arguments.question,
            sub_questions=arguments.sub_questions,
            progress=context.progress,
        )
        ok = outcome.status in {"completed", "partial"}
        return ToolResult(
            ok=ok,
            code=f"WEB_RESEARCH_{outcome.status.upper()}",
            data={"research": outcome.checkpoint()},
            model_visible_summary=outcome.model_observation(),
            retryable=outcome.status in {"failed", "no_results"},
        )


class WebSearchTool(AgentTool[WebSearchArgs]):
    """One quick web look-up (app/agent/websearch.py): title, site, snippet."""

    name = "web_search"
    description = (
        "快速联网搜一下你不认识或拿不准的东西：网络梗、流行语、缩写、表情包出处、"
        "最近发生的事、陌生名词。只返回几条网页摘要，比 web_research 快很多。"
        "不要用来搜具体的人（找人用 find_people），用户自己的资料也不要搜。"
    )
    risk_level = ToolRisk.R0_READ_ONLY
    args_model = WebSearchArgs

    def execute(self, context: ToolContext, arguments: WebSearchArgs) -> ToolResult:
        from app.agent.websearch import lookup, lookup_summary

        result = lookup(arguments.query, user_id=context.user_id)
        return ToolResult(
            ok=result.status in {"ok", "no_results"},
            code=f"WEB_SEARCH_{result.status.upper()}",
            data={"web_search": lookup_summary(result)},
            model_visible_summary=result.for_model(),
        )


class ToolRegistry:
    def __init__(self) -> None:
        tools: list[AgentTool[Any]] = [
            GetMyProfileTool(),
            ProposeProfilePatchTool(),
            FindPeopleTool(),
            CreateRequestDraftTool(),
            CreatePeopleSearchDraftTool(),
            CreateOfferDraftTool(),
            PublishRequestTool(),
            RunPeopleSearchTool(),
            RunMatchingTool(),
            GetMatchResultsTool(),
            ExplainCandidateTool(),
            DraftInvitationTool(),
            SendInvitationTool(),
            RefineMatchPreferencesTool(),
            ApplyRequestPatchTool(),
            SearchMyMemoriesTool(),
            ProposeMemoryChangesTool(),
            DraftMeetingAgendaTool(),
            SummarizeConversationTool(),
            RecordOutcomeTool(),
            WebResearchTool(),
            WebSearchTool(),
        ]
        self._tools = {tool.name: tool for tool in tools}

    def get(self, name: str) -> AgentTool[Any]:
        try:
            return self._tools[name]
        except KeyError:
            raise ToolError(f"Unknown or prohibited tool: {name}")

    def schemas(self) -> list[dict[str, Any]]:
        return [tool.schema() for tool in self._tools.values()]
