"""官方频道 = 按主题自动收录的信息流（12-12 CTO）。

发帖时用关键词把帖子归到官方频道（content_post_channel_tag），频道页显示
「发在这个频道的帖子 + 内容对得上这个主题的帖子」。不调模型：发帖不能等，
关键词够便宜、结果可预期；以后要换成向量也只改 ``classify``。

同一套关键词也用来把用户的兴趣（加入的官方频道、Tiro 记住的事、主页标签）
换成官方频道，给发现「综合」做轻量加权（``interest_channel_ids``）。
"""

import re
import uuid
from collections.abc import Iterable

from sqlmodel import Session, col, select

from app.content.models import Channel, ChannelMembership, PostChannelTag

# slug -> 关键词（小写比较；中文按子串匹配）
KEYWORDS: dict[str, tuple[str, ...]] = {
    "design": (
        "设计",
        "ui",
        "ux",
        "figma",
        "海报",
        "排版",
        "配色",
        "字体",
        "视觉",
        "品牌",
        "插画",
        "建筑",
        "室内",
    ),
    "product": (
        "产品经理",
        "需求",
        "原型",
        "prd",
        "用户调研",
        "用户研究",
        "增长",
        "上线",
        "迭代",
        "竞品",
        "mvp",
    ),
    "ai": (
        "ai",
        "人工智能",
        "大模型",
        "gpt",
        "chatgpt",
        "deepseek",
        "llm",
        "claude",
        "prompt",
        "提示词",
        "机器学习",
        "深度学习",
        "智能体",
        "agent",
        "aigc",
    ),
    "code": (
        "编程",
        "代码",
        "程序",
        "python",
        "java",
        "javascript",
        "typescript",
        "react",
        "前端",
        "后端",
        "算法",
        "leetcode",
        "力扣",
        "github",
        "bug",
        "数据库",
        "开发",
    ),
    "photo": (
        "摄影",
        "拍照",
        "照片",
        "相机",
        "镜头",
        "胶片",
        "扫街",
        "构图",
        "修图",
        "随手拍",
    ),
    "film": (
        "电影",
        "影片",
        "观影",
        "导演",
        "影评",
        "院线",
        "纪录片",
        "豆瓣评分",
        "剧集",
        "美剧",
        "动画电影",
    ),
    "read": (
        "读书",
        "阅读",
        "书单",
        "小说",
        "读完",
        "这本书",
        "作者",
        "书评",
        "kindle",
        "图书馆借",
    ),
    "music": (
        "音乐",
        "歌",
        "专辑",
        "吉他",
        "钢琴",
        "乐队",
        "演唱会",
        "live",
        "作曲",
        "编曲",
        "唱歌",
        "耳机",
    ),
    "sport": (
        "运动",
        "篮球",
        "足球",
        "排球",
        "羽毛球",
        "乒乓",
        "网球",
        "跑步",
        "夜跑",
        "马拉松",
        "健身",
        "游泳",
        "骑行",
        "登山",
        "徒步",
        "滑板",
        "轮滑",
        "瑜伽",
        "球赛",
        "约球",
        "打球",
        "撸铁",
        "减脂",
    ),
    "campus-life": (
        "校园",
        "学校",
        "宿舍",
        "食堂",
        "社团",
        "期末",
        "考试",
        "选课",
        "室友",
        "图书馆",
        "开学",
        "军训",
        "饭搭子",
        "搭子",
        "学长",
        "学姐",
        "校区",
    ),
}

# 一条帖子最多归几个官方频道（太泛的帖子不刷屏）
MAX_TAGS = 2


def _matcher(words: tuple[str, ...]) -> re.Pattern[str]:
    # 英文词要整词匹配（"ai" 不能命中 "email"），中文按子串
    parts = [
        rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])" if w.isascii() else re.escape(w)
        for w in words
    ]
    return re.compile("|".join(parts))


_PATTERNS = {slug: _matcher(words) for slug, words in KEYWORDS.items()}


def classify(text: str) -> list[str]:
    """官方频道 slug，按命中的不同关键词数从多到少。"""
    low = (text or "").casefold()
    if not low.strip():
        return []
    hits = []
    for slug, pattern in _PATTERNS.items():
        n = len(set(pattern.findall(low)))
        if n:
            hits.append((-n, slug))
    return [slug for _, slug in sorted(hits)[:MAX_TAGS]]


def official_channels(session: Session) -> dict[str, uuid.UUID]:
    """slug -> id，只含官方频道（没挂社群的）。"""
    return dict(
        session.exec(
            select(Channel.slug, Channel.id).where(
                col(Channel.community_id).is_(None),
                Channel.status == "ACTIVE",
            )
        ).all()
    )


def tag_post(session: Session, post_id: uuid.UUID, text: str) -> list[uuid.UUID]:
    """发帖时调用：给帖子加官方频道标记（调用方提交）。"""
    slugs = classify(text)
    if not slugs:
        return []
    ids = official_channels(session)
    out = [ids[s] for s in slugs if s in ids]
    for channel_id in out:
        session.add(PostChannelTag(post_id=post_id, channel_id=channel_id))
    return out


def _texts_from(value: object) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _texts_from(v)
    elif isinstance(value, list):
        for v in value:
            yield from _texts_from(v)


def interest_channel_ids(session: Session, user_id: uuid.UUID) -> set[uuid.UUID]:
    """用户感兴趣的官方频道：加入的官方频道 + Tiro 记忆和主页标签里对得上的主题。
    关了「Tiro 用记忆」的人只看加入的频道。固定 4 条查询。"""
    from app.agent.models import AgentPreference, MemoryItem
    from app.content.profiles import PublicProfile, PublicProfileTag

    ids = official_channels(session)
    joined = (
        set(
            session.exec(
                select(ChannelMembership.channel_id).where(
                    ChannelMembership.user_id == user_id,
                    col(ChannelMembership.channel_id).in_(list(ids.values())),
                )
            ).all()
        )
        if ids
        else set()
    )
    pref = session.get(AgentPreference, user_id)
    texts: list[str] = []
    if pref is None or pref.use_memory:
        for content in session.exec(
            select(MemoryItem.content)
            .where(
                MemoryItem.owner_id == user_id,
                col(MemoryItem.revoked_at).is_(None),
                MemoryItem.subject_type == "SELF",
            )
            .order_by(col(MemoryItem.created_at).desc())
            .limit(50)
        ).all():
            texts.extend(_texts_from(content))
    profile = session.exec(
        select(PublicProfile).where(PublicProfile.user_id == user_id)
    ).first()
    if profile is not None:
        texts += [profile.headline or "", profile.bio or ""]
    texts += list(
        session.exec(
            select(PublicProfileTag.text).where(
                PublicProfileTag.user_id == user_id,
            )
        ).all()
    )
    from_text = {ids[s] for t in texts for s in classify(t) if s in ids}
    return joined | from_text
