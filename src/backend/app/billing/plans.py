"""所有套餐、价格和额度都在这里改。

价格以分为单位（1800 = ¥18）。免费档的模型额度直接读 settings 里的
AGENT_DAILY_*、FREE_*、STICKER_MAX_PER_USER，所以环境变量和测试改那几个值仍然生效；
付费档的额度取「本档数值」和「免费档数值」里较大的那个，永远不会比免费少。
"""

from dataclasses import dataclass, field

from app.core.config import settings

FREE = "free"
PLUS = "plus"
CLUB = "club"
EVENT = "event"

USER_PLANS = (PLUS,)
COMMUNITY_PLANS = (CLUB, EVENT)

# 免费群的人数上限是 settings.COMMUNITY_DEFAULT_MAX_MEMBERS（新建的群；老群保留建群时的上限）。


@dataclass(frozen=True)
class UserLimits:
    agent_runs_per_day: int
    agent_tokens_per_day: int
    group_tiro_replies_per_day: int  # 群里 @Tiro 的闲聊回复（总结另算）
    open_needs: int  # 同时进行中的「我的需求」
    stickers: int  # 收藏表情上限
    people_results: int  # 一次找人最多给几位候选


@dataclass(frozen=True)
class CommunityLimits:
    max_members: int
    features: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True)
class Product:
    """能买的东西：一个套餐 + 一段时长 + 价格。"""

    sku: str
    plan: str
    name: str
    price_fen: int
    days: int
    unit: str  # 显示用：月 / 年 / 学期 / 场


PRODUCTS: dict[str, Product] = {
    p.sku: p
    for p in (
        Product("plus_month", PLUS, "Tiro Plus 月卡", 1800, 31, "月"),
        Product("plus_year", PLUS, "Tiro Plus 年卡", 19800, 366, "年"),
        Product("club_term", CLUB, "社团版", 19900, 150, "学期"),
        Product("event_once", EVENT, "赛事版", 49900, 60, "场"),
    )
}

PLAN_NAMES = {FREE: "免费版", PLUS: "Tiro Plus", CLUB: "社团版", EVENT: "赛事版"}

# 组织套餐的功能开关（前端按这些 key 显示；后端按它们放行）。
F_MEMBER_EXPORT = "member_export"
F_ANNOUNCE = "announcements"  # 公告和 @所有人
F_GROUP_SUMMARY = "group_summary"  # 群 Tiro 回复/总结不占成员个人的群回复次数
F_ADMIN_TOOLS = "admin_tools"
F_TEAM_MATCHING = "team_matching"  # 报名组队频道
F_BROADCAST = "organizer_broadcast"
F_TEAM_STATS = "teamup_stats"
F_CHANNEL = "community_channel"  # 社群频道（一个群一个，发现里可搜到可加入）

_PLUS_USER = UserLimits(
    agent_runs_per_day=150,
    agent_tokens_per_day=800_000,
    group_tiro_replies_per_day=60,
    open_needs=20,
    stickers=1000,
    people_results=10,
)

_COMMUNITY = {
    CLUB: CommunityLimits(
        2000,
        frozenset({F_MEMBER_EXPORT, F_ANNOUNCE, F_GROUP_SUMMARY, F_ADMIN_TOOLS, F_CHANNEL}),
    ),
    EVENT: CommunityLimits(
        3000,
        frozenset(
            {
                F_MEMBER_EXPORT,
                F_ANNOUNCE,
                F_GROUP_SUMMARY,
                F_ADMIN_TOOLS,
                F_TEAM_MATCHING,
                F_BROADCAST,
                F_TEAM_STATS,
                F_CHANNEL,
            }
        ),
    ),
}


def free_user_limits() -> UserLimits:
    return UserLimits(
        agent_runs_per_day=settings.AGENT_DAILY_RUNS_PER_USER,
        agent_tokens_per_day=settings.AGENT_DAILY_TOKENS_PER_USER,
        group_tiro_replies_per_day=settings.FREE_GROUP_TIRO_REPLIES_PER_DAY,
        open_needs=settings.FREE_OPEN_NEEDS,
        stickers=settings.STICKER_MAX_PER_USER,
        people_results=5,
    )


def user_limits(plan: str) -> UserLimits:
    free = free_user_limits()
    if plan != PLUS:
        return free
    return UserLimits(
        **{
            k: max(getattr(_PLUS_USER, k), getattr(free, k))
            for k in free.__dataclass_fields__
        }
    )


def community_limits(plans: list[str], own_max_members: int) -> CommunityLimits:
    """多个组织套餐同时有效时取并集；人数上限不低于群自己的上限（老群保留 500）。"""
    caps = [own_max_members] + [
        _COMMUNITY[p].max_members for p in plans if p in _COMMUNITY
    ]
    features: set[str] = set()
    for p in plans:
        if p in _COMMUNITY:
            features |= _COMMUNITY[p].features
    return CommunityLimits(max(caps), frozenset(features))


def plan_scope(plan: str) -> str:
    return "community" if plan in COMMUNITY_PLANS else "user"
