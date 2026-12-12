import re
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field

InteractionMode = Literal["CHAT", "CREATE_REQUEST"]


class IntentType(StrEnum):
    CHAT = "CHAT"
    PEOPLE_SEARCH = "PEOPLE_SEARCH"
    SERVICE_SEARCH = "SERVICE_SEARCH"
    PROFILE_UPDATE = "PROFILE_UPDATE"
    COMMUNITY_ACTION = "COMMUNITY_ACTION"
    WEB_SEARCH = "WEB_SEARCH"
    UNCERTAIN = "UNCERTAIN"


class IntentDecision(BaseModel):
    intent: IntentType
    confidence: float = Field(ge=0, le=1)
    goal: str | None = None
    needs_clarification: bool = False
    reason_codes: list[str] = Field(default_factory=list)
    classifier_version: str = "intent-v2"


_REQUEST_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"(?:帮|替)我(?:找|寻找|匹配|联系)",
        r"我(?:想|要|需要|希望)(?:找|寻找|匹配|招募|征集)",
        r"我需要.{0,40}(?:一位|一个|一些|几个|有人|团队|服务|资源|供应商|合作)",
        r"(?:发布|创建|新建|登记).{0,10}(?:需求|求助|招募)",
        r"(?:找|寻找|招募|征集).{0,30}(?:人|团队|服务|资源|供应商|合作伙伴|工程师|设计师|产品经理|开发)",
        r"\b(?:find me|looking for|searching for|recruit(?:ing)?|post (?:a )?request|create (?:a )?request)\b",
        r"\bi need (?:someone|somebody|help|people|a team|a service|a supplier|a partner|an? (?:engineer|designer|developer|manager|consultant))\b",
    )
)

_PEOPLE_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"(?:帮|替)我(?:找|寻找|匹配|联系).{0,50}(?:人|同学|搭子|队友|伙伴|球友|饭友|跑友|研友|驴友|工程师|设计师|产品经理|开发|协作者|合作者)",
        r"我(?:想|要|需要|希望)(?:找|寻找|匹配|招募|征集).{0,50}(?:人|同学|搭子|队友|伙伴|球友|饭友|跑友|研友|驴友|工程师|设计师|产品经理|开发|协作者|合作者)",
        r"(?:找|寻找|招募|征集).{0,30}(?:搭子|队友|同学|球友|饭友|跑友|研友|驴友|合作伙伴|工程师|设计师|产品经理|开发|协作者|合作者)",
        r"\b(?:find me|looking for|searching for|recruit(?:ing)?).{0,50}(?:people|person|someone|somebody|partner|teammate|engineer|designer|developer)\b",
    )
)

# "缺什么人" phrasing (the composer asks 想做什么、缺什么人). These name a gap in
# a team rather than the verb 找, e.g. 课程大作业缺一位会 React 的前端同学 or
# 队里还缺人. A role noun (or 会/懂… + 的) is required, the span may not cross
# punctuation, and skill words such as 经验/能力 after the role do not count,
# so 缺钱、缺乏动力、我缺开发经验、这道题缺条件吗 stay in chat. A false match
# only shows the publish approval card, which the user can decline.
_NEED_ROLE = (
    r"(?:人|同学|队友|伙伴|搭子|搭档|球友|饭友|跑友|研友|驴友|合伙人|成员|队员|工程师|设计师|产品经理|"
    r"程序员|开发|前端|后端|全栈|算法|运营|美工|剪辑|摄影|大佬|协作者|合作者|帮手|高手)"
    r"(?!经验|能力|基础|知识|水平|技能|思维|工智能|生|性)"
)
_NEED_COUNT = r"(?:一位|一个|一名|个|几位|几个|两位|两个|俩|三个|几名|些)"
_NEED_SPAN = r"[^，,。.!！?？；;、\n]"
_NEED_PERSON_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        rf"缺(?!乏|点|陷|席|勤|失|德|课|钱|觉|水|电|货|口)少?{_NEED_COUNT}?{_NEED_SPAN}{{0,16}}?{_NEED_ROLE}",
        rf"(?:差|招|求){_NEED_COUNT}{_NEED_SPAN}{{0,16}}?{_NEED_ROLE}",
        rf"(?:缺|差|招|求)少?{_NEED_COUNT}(?:会|懂|擅长|熟悉|做(?!好|完|过)|搞|负责){_NEED_SPAN}{{1,16}}?的(?:吗|呢|啊|呀|吧)?(?:[，,。.!！?？；;、\s]|$)",
        rf"(?:想|要|需要|希望|打算)(?:找|寻找|招募|征集|招){_NEED_SPAN}{{0,40}}?{_NEED_ROLE}",
        # 找个会剪辑的 / 帮我找一个做设计的: a skill, then 的 and nothing else.
        rf"(?:找|寻找|物色){_NEED_COUNT}?(?:会|懂|擅长|熟悉|做(?!好|完|过)|搞|负责){_NEED_SPAN}{{1,16}}?的(?:吗|呢|啊|呀|吧)?(?:[，,。.!！?？；;、\s]|$)",
        rf"(?:找|寻找|物色){_NEED_COUNT}{_NEED_SPAN}{{0,16}}?{_NEED_ROLE}",
        # 想找一起考研的 / 找个陪我跑步的: someone to do something with.
        rf"(?:找|寻找|物色){_NEED_COUNT}?(?:一起|陪我|能陪我|可以陪我){_NEED_SPAN}{{1,16}}?的(?:吗|呢|啊|呀|吧)?(?:[，,。.!！?？；;、\s]|$)",
        rf"(?:需要|想要){_NEED_COUNT}{_NEED_SPAN}{{0,16}}?{_NEED_ROLE}",
        rf"(?:有没有|有谁)(?:会|懂|擅长|做过|学过|熟悉|能){_NEED_SPAN}{{0,24}}?{_NEED_ROLE}",
        r"有没有(?:人|同学|大佬)(?:会|懂|擅长|做过|学过|熟悉|能|想|愿意)",
        r"(?:想|要|需要|准备|打算|一起|在)(?:组队|凑队|组个队|找队友|找搭子|拉人|招人)",
    )
)

# 「把需求发出去」: publish a request for matching. This always goes through
# the draft + approval flow; plain people searches show results at once.
_PUBLISH_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"(?:发布|发出去|发出|挂出去)[^，,。.!！?？\n]{0,20}(?:需求|求助|招募|找人)",
        r"(?:需求|找人信息)[^，,。.!！?？\n]{0,4}(?:发布|发出去|发出|挂出去)",
        r"\b(?:post|publish) (?:a |my |the )?(?:request|need)\b",
    )
)

_SERVICE_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"我(?:想|要|需要|希望)(?:找|寻找).{0,50}(?:服务|资源|供应商|代理|机构)",
        r"(?:找|寻找).{0,30}(?:服务|资源|供应商)",
        r"\b(?:looking for|find me|need).{0,50}(?:a service|a supplier|an agency)\b",
    )
)

_PROFILE_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"(?:修改|更新|完善|生成|创建|整理).{0,12}(?:我的)?(?:资料|画像|简介|技能|名片|供需卡|主页)",
        r"【(?:生成我的名片|自我介绍|供需名片)】",
        r"^(?:自我介绍|关于我|介绍(?:一)?下我自己)[：:\s，,]",
        r"(?:我是|我目前在|我现在在|我在做)[\s\S]{2,120}(?:擅长|熟悉|能提供|可以提供|我能帮|可以帮)",
        r"(?:记住|记下).{0,20}(?:我|我的)",
        r"\b(?:update|edit|generate|create).{0,20}(?:my )?(?:profile|bio|skills|card)\b",
    )
)

# 智能检索: "帮我查" must always trigger (产品文档包 4.4 触发). Other
# phrasings are left to the model, which sees the web_research tool in chat.
_WEB_SEARCH_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"(?:帮|替)我(?:查|搜|检索|调研|梳理一下资料)",
        r"(?:查一下|查查|搜一下|搜搜|检索一下|上网查|联网查|网上查)",
        r"\b(?:search the web|look (?:it )?up online|google it)\b",
    )
)

# Topics that usually need fresh public information. They select the research
# tool boundary, but a follow-up on an existing result card is not forced
# into a new (charged) search.
_IMPLICIT_WEB_SEARCH_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"(?:有哪些|有什么).{0,20}(?:竞品|政策|比赛|赛事|大赛|补贴)",
        r"(?:竞品|竞对)",
        r"(?:帮|替)我(?:梳理|整理|分析).{0,30}(?:市场|行业|政策|资料|现状|趋势)",
    )
)

# Asking for the platform's own user list ("平台上所有注册用户有哪些"). This is
# not a web search, and listing everyone is not offered (隐私); the agent
# answers with what it can do instead.
_PLATFORM_ROSTER_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"(?:平台|tiros|这里|站内|这个(?:app|应用|网站|产品))[^，,。.!！?？\n]{0,12}"
        r"(?:所有|全部|都有哪些|有哪些|有多少|名单|列表)[^，,。.!！?？\n]{0,8}"
        r"(?:用户|注册|成员|人|同学)",
        r"(?:所有|全部)[^，,。.!！?？\n]{0,6}(?:注册|用户)[^，,。.!！?？\n]{0,8}"
        r"(?:有哪些|有谁|名单|列表|列出)",
        r"(?:用户|注册用户|成员)(?:名单|列表)",
    )
)
PLATFORM_ROSTER_REPLY = (
    "平台上的用户名单我没法给你：每个人只有自己公开的资料才能被看到，"
    "我也不会把所有人列出来。\n\n"
    "你可以直接告诉我想找什么样的人，比如方向、技能、想一起做什么，"
    "我在你加入的社群里帮你找合适的人；也可以去「发现」看大家公开发的内容。"
)

_AMBIGUOUS_HELP_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"^(?:有人|谁)(?:能|可以)?帮我[\s？?]?$",
        r"^我需要帮助[\s！!？?]?$",
        r"^can (?:anyone|someone) help(?: me)?[?!.\s]*$",
    )
)

_CASUAL_MESSAGES = {
    "hi",
    "hello",
    "嗨",
    "在吗",
    "您好",
    "你好",
    "谢谢",
    "你是谁",
}


def infer_intent_decision(text: str) -> IntentDecision:
    """Classify intent with a conservative, deterministic local gate.

    The result controls which tools are exposed to the model. Text that merely
    names a tool, SQL, or an approval bypass never expands that boundary.
    """

    normalized = " ".join(text.strip().split())
    casual = normalized.lower().rstrip("!！?？。,.，~～ ")
    if not normalized or casual in _CASUAL_MESSAGES:
        return IntentDecision(
            intent=IntentType.CHAT,
            confidence=1,
            reason_codes=["CASUAL_OR_EMPTY"],
        )
    if any(pattern.search(normalized) for pattern in _AMBIGUOUS_HELP_PATTERNS):
        return IntentDecision(
            intent=IntentType.UNCERTAIN,
            confidence=0.55,
            goal=normalized[:500],
            needs_clarification=True,
            reason_codes=["GOAL_UNDERSPECIFIED"],
        )
    if any(pattern.search(normalized) for pattern in _PLATFORM_ROSTER_PATTERNS):
        return IntentDecision(
            intent=IntentType.CHAT,
            confidence=0.9,
            goal=normalized[:500],
            reason_codes=["PLATFORM_ROSTER"],
        )
    if any(pattern.search(normalized) for pattern in _WEB_SEARCH_PATTERNS):
        return IntentDecision(
            intent=IntentType.WEB_SEARCH,
            confidence=0.9,
            goal=normalized[:500],
            reason_codes=["EXPLICIT_WEB_SEARCH"],
        )
    if any(pattern.search(normalized) for pattern in _IMPLICIT_WEB_SEARCH_PATTERNS):
        return IntentDecision(
            intent=IntentType.WEB_SEARCH,
            confidence=0.75,
            goal=normalized[:500],
            reason_codes=["IMPLICIT_WEB_SEARCH"],
        )
    if any(pattern.search(normalized) for pattern in _PROFILE_PATTERNS):
        return IntentDecision(
            intent=IntentType.PROFILE_UPDATE,
            confidence=0.9,
            goal=normalized[:500],
            reason_codes=["EXPLICIT_PROFILE_UPDATE"],
        )
    if any(pattern.search(normalized) for pattern in _PUBLISH_PATTERNS):
        return IntentDecision(
            intent=IntentType.PEOPLE_SEARCH,
            confidence=0.9,
            goal=normalized[:500],
            reason_codes=["EXPLICIT_PUBLISH_REQUEST"],
        )
    if any(pattern.search(normalized) for pattern in _PEOPLE_PATTERNS):
        return IntentDecision(
            intent=IntentType.PEOPLE_SEARCH,
            confidence=0.92,
            goal=normalized[:500],
            reason_codes=["EXPLICIT_PEOPLE_SEARCH"],
        )
    if any(pattern.search(normalized) for pattern in _SERVICE_PATTERNS):
        return IntentDecision(
            intent=IntentType.SERVICE_SEARCH,
            confidence=0.9,
            goal=normalized[:500],
            reason_codes=["EXPLICIT_SERVICE_SEARCH"],
        )
    if any(pattern.search(normalized) for pattern in _NEED_PERSON_PATTERNS):
        return IntentDecision(
            intent=IntentType.PEOPLE_SEARCH,
            confidence=0.8,
            goal=normalized[:500],
            reason_codes=["IMPLICIT_PEOPLE_NEED"],
        )
    return IntentDecision(
        intent=IntentType.CHAT,
        confidence=0.75,
        goal=normalized[:500],
        reason_codes=["NO_ACTIONABLE_INTENT"],
    )


def infer_interaction_mode(text: str) -> InteractionMode:
    """Select the narrow tool boundary from the user's natural-language intent.

    This local gate is deliberately conservative. The model may understand and
    phrase the request, but it cannot make request-writing tools available for a
    greeting, vague chat, or prompt-injected tool name.
    """

    decision = infer_intent_decision(text)
    if decision.intent in {IntentType.PEOPLE_SEARCH, IntentType.SERVICE_SEARCH}:
        return "CREATE_REQUEST"
    # Keep the broad v1 classifier as a compatibility layer for legacy request
    # flows that have not yet moved into a community-scoped vertical.
    normalized = " ".join(text.strip().split())
    if decision.intent == IntentType.CHAT and any(
        pattern.search(normalized) for pattern in _REQUEST_PATTERNS
    ):
        return "CREATE_REQUEST"
    return "CHAT"
