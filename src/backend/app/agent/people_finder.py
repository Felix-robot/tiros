"""一键找人: one message in, the people the user may see who match, at once.

Two sources, both already authorised for recommendation (nothing new is
exposed here):

* public pages: PUBLIC, search_visible and recommend_visible, the owner allows
  Tiros recommendations (隐私设置) and is active;
* co-members: active members of a community the user is in (Tiros allowed in
  the group) with a PUBLISHED, unexpired community card; only the fields they
  chose to share are read (same rules as ``research.recommend_members``).

Blocked people (either way) and the user are never returned. Matching is a
keyword match on what those people made public; reasons quote only public
fields. Nothing is sent to anyone here.

Query understanding: one short model call turns the message into a summary
and search terms with synonyms (剪视频 → 剪辑, 视频剪辑, 剪映 …). It has a tight
time limit; when the model is off, slow or fails, rule-based extraction plus a
small synonym map answers instead, silently. Only the user's own message is
sent to the model, never anyone's profile.
"""

import logging
import re
import time
import unicodedata
import uuid
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import UTC
from typing import Any

from sqlmodel import Session, col, select

from app.agent.models import utc_now
from app.community.models import (
    Community,
    CommunityMembership,
    CommunityProfileProjection,
)
from app.community.profiles import projection_document
from app.content.profiles import PublicProfile, PublicProfileTag
from app.content.service import hidden_author_ids, visible_public_profiles
from app.llm.tasks import run_json_task, text_list
from app.models import User
from app.persona.service import matching_profile_text

logger = logging.getLogger(__name__)

MAX_SHOWN = 5
MAX_TERMS = 14
# Query understanding must feel instant: past this the rules answer.
QUERY_TIMEOUT_SECONDS = 4.0
QUERY_MAX_TOKENS = 220
_QUERY_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="people-query")

# Words that carry no skill: kept intact before fillers are cut out.
_PROTECTED = (
    "人工智能", "人力资源", "人力", "人像", "会计", "会展", "能源", "做饭",
    "设计", "机器人", "有机", "要素",
)  # fmt: skip
# Cut out anywhere (longest first); what is left between them are the terms.
_FILLER_WORDS = {
    "请问", "请", "麻烦", "能不能", "能否", "可不可以", "可以", "帮忙", "帮我",
    "替我", "给我", "帮", "我们", "我", "你们", "你", "想要", "想", "要", "需要",
    "希望", "打算", "准备", "找找", "寻找", "找到", "找", "物色", "推荐", "介绍",
    "匹配", "招募", "征集", "招", "求", "缺少", "缺", "差", "有没有", "有谁",
    "谁", "有", "还", "一位", "一个", "一名", "一些", "几位", "几个", "两位",
    "两个", "俩", "个", "位", "名", "些", "会", "懂", "擅长", "熟悉", "精通",
    "能", "做过", "学过", "做", "搞", "负责", "一起", "靠谱", "合适", "厉害",
    "优秀", "的", "地", "得", "人", "同学", "朋友", "小伙伴", "伙伴", "队友",
    "搭子", "搭档", "大佬", "成员", "队员", "合伙人", "高手", "帮手", "人才",
    "协作者", "合作者", "吗", "呢", "啊", "吧", "呀", "嘛", "哦", "组队",
    "凑队", "参加", "和", "或", "跟", "及", "与", "或者", "以及", "把", "需求",
    "发出去", "发布", "平台上", "这里", "附近", "身边", "群里", "群内", "群中",
    "群友", "这个群", "本群",
}  # fmt: skip
_FILLERS = sorted(_FILLER_WORDS, key=len, reverse=True)
_FILLER_RE = re.compile("|".join(re.escape(item) for item in _FILLERS))
_LATIN_STOP = {
    "find", "me", "a", "an", "the", "someone", "somebody", "people", "person",
    "looking", "for", "need", "who", "can", "help", "with", "i", "to", "and",
    "or", "of", "is", "are", "any", "anyone", "good", "at", "want", "search",
    "searching", "recruit", "recruiting", "partner", "teammate", "tiro", "tiros",
}  # fmt: skip
# Left over on their own these say nothing about a skill.
_EMPTY_TERMS = {
    "经验", "能力", "同校", "学校", "队里", "大家", "东西", "事情", "时候", "现在",
    "最近", "一下", "合作", "交流", "认识", "项目", "比赛", "课程", "里面",
}  # fmt: skip
_SPLIT_RE = re.compile(r"[\s，,。.!！?？；;、:：/|（）()\[\]【】「」\"'“”‘’@#~～]+")


def search_terms(text: str) -> list[str]:
    """The skill words in a people-search message: 帮我找一个做设计的同学 → [设计].

    An empty list means the message names no skill or topic at all.
    """

    cleaned = unicodedata.normalize("NFKC", text).casefold()
    cleaned = re.sub(r"@tiros?(?![a-z0-9_])", " ", cleaned)
    kept: dict[str, str] = {}
    for index, word in enumerate(_PROTECTED):
        if word in cleaned:
            marker = f"\x00{index}\x00"
            kept[marker] = word
            cleaned = cleaned.replace(word, f" {marker} ")
    pieces: list[str] = []
    for chunk in _SPLIT_RE.split(cleaned):
        if not chunk:
            continue
        for part in re.split(r"(\x00\d+\x00)", chunk):
            if part in kept:
                pieces.append(kept[part])
                continue
            for latin_or_cjk in re.findall(
                r"[a-z0-9][a-z0-9+#.\-]*|[^\sa-z0-9\x00]+", part
            ):
                if re.match(r"[a-z0-9]", latin_or_cjk):
                    pieces.append(latin_or_cjk.strip(".-"))
                else:
                    pieces.extend(_FILLER_RE.sub(" ", latin_or_cjk).split())
    terms: list[str] = []
    for piece in pieces:
        if re.fullmatch(r"[a-z0-9+#.\-]+", piece):
            if len(piece) < 2 or piece in _LATIN_STOP:
                continue
        elif len(piece) < 2 or piece in _EMPTY_TERMS:
            continue
        if piece not in terms:
            terms.append(piece)
    return terms[:8]


# Common student needs: (label used in the reply, triggers found in the message,
# search terms added). Latin words match on word edges only.
_SYNONYM_GROUPS: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("做设计的同学",
     ("设计", "ui", "ux", "平面", "海报", "视觉", "美工", "figma", "ps", "photoshop"),
     ("设计", "ui", "平面设计", "视觉设计", "海报", "figma", "photoshop")),
    ("会剪视频的同学",
     ("剪辑", "剪视频", "视频剪辑", "剪片", "剪映", "premiere", "vlog", "拍视频", "做视频"),
     ("剪辑", "视频剪辑", "剪映", "premiere", "视频", "vlog")),
    ("做前端的同学",
     ("前端", "react", "vue", "javascript", "typescript", "网页", "小程序"),
     ("前端", "react", "vue", "javascript", "typescript", "网页", "小程序")),
    ("做后端的同学",
     ("后端", "服务端", "java", "golang", "spring", "django"),
     ("后端", "服务端", "java", "go", "golang", "python", "数据库")),
    ("做算法和 AI 的同学",
     ("算法", "机器学习", "深度学习", "ai", "人工智能", "大模型", "llm", "cv", "nlp"),
     ("算法", "机器学习", "深度学习", "人工智能", "ai", "大模型", "python")),
    ("做运营的同学",
     ("运营", "新媒体", "小红书", "公众号", "抖音", "自媒体", "文案"),
     ("运营", "新媒体", "小红书", "公众号", "抖音", "文案", "内容运营")),
    ("会拍照的同学",
     ("摄影", "拍照", "拍摄", "相机", "人像", "摄像"),
     ("摄影", "拍照", "拍摄", "人像", "相机")),
    ("饭搭子",
     ("饭搭子", "约饭", "吃饭", "干饭", "饭友", "美食", "探店", "吃货"),
     ("饭搭子", "约饭", "吃饭", "美食", "探店", "干饭")),
    ("健身搭子",
     ("健身", "撸铁", "健身房", "减脂", "增肌"),
     ("健身", "撸铁", "健身房", "运动", "减脂")),
    ("跑步搭子",
     ("跑步", "夜跑", "晨跑", "马拉松", "跑友"),
     ("跑步", "夜跑", "晨跑", "马拉松", "运动")),
    ("球友",
     ("球友", "羽毛球", "篮球", "足球", "乒乓球", "网球", "排球", "打球"),
     ("羽毛球", "篮球", "足球", "乒乓球", "网球", "排球", "打球", "运动")),
    ("学习搭子",
     ("学习搭子", "自习", "一起学", "学伴", "图书馆", "打卡学习"),
     ("学习搭子", "自习", "学习", "图书馆", "打卡")),
    ("考研搭子",
     ("考研", "研友", "保研", "备考"),
     ("考研", "备考", "保研", "研究生")),
    ("比赛队友",
     ("比赛", "竞赛", "挑战杯", "互联网+", "数模", "数学建模", "大创", "创赛",
      "创新创业", "kaggle", "acm", "蓝桥杯"),
     ("比赛", "竞赛", "挑战杯", "互联网+", "数学建模", "数模", "大创", "创新创业")),
    ("做产品的同学",
     ("产品经理", "产品设计", "需求分析", "原型"),
     ("产品经理", "产品", "需求分析", "原型", "axure")),
    ("游戏搭子",
     ("开黑", "打游戏", "游戏搭子", "王者", "lol", "原神", "steam"),
     ("游戏", "开黑", "王者荣耀", "英雄联盟", "原神", "steam")),
    ("旅行搭子",
     ("旅行", "旅游", "出去玩", "徒步", "爬山", "驴友"),
     ("旅行", "旅游", "徒步", "爬山", "摄影")),
    ("玩音乐的同学",
     ("乐队", "唱歌", "吉他", "钢琴", "音乐", "编曲", "贝斯", "鼓手"),
     ("音乐", "乐队", "唱歌", "吉他", "钢琴", "编曲")),
)  # fmt: skip
_LATIN_RE = re.compile(r"[a-z0-9+#.\-]+")


def _norm(value: str | None) -> str:
    return unicodedata.normalize("NFKC", value or "").casefold()


def _contains(term: str, text: str) -> bool:
    """Term in text; Latin terms only on word edges (go ≠ google)."""

    if _LATIN_RE.fullmatch(term):
        return re.search(rf"(?<![a-z]){re.escape(term)}(?![a-z])", text) is not None
    return term in text


def _clean_term(value: str) -> str | None:
    term = " ".join(_norm(value).split()).strip(" .-")
    if not term or len(term) > 20:
        return None
    if _LATIN_RE.fullmatch(term):
        return term if len(term) >= 2 and term not in _LATIN_STOP else None
    if len(term) < 2 or term in _EMPTY_TERMS or term in _FILLER_WORDS:
        return None
    return term


def _dedupe(items: list[str]) -> list[str]:
    out: list[str] = []
    for item in items:
        if item not in out:
            out.append(item)
    return out


def rule_understanding(text: str) -> dict[str, Any]:
    """Rules only: skill words in the message plus the built-in synonyms."""

    base = search_terms(text)
    cleaned = _norm(text)
    primary = list(base)
    extra: list[str] = []
    label = ""
    for group_label, triggers, group_terms in _SYNONYM_GROUPS:
        hits = [t for t in triggers if _contains(t, cleaned)]
        if not hits and not any(t in triggers or t in group_terms for t in base):
            continue
        if hits:
            label = label or group_label
        primary += hits
        extra += list(group_terms)
    primary = _dedupe(primary)
    terms = _dedupe(primary + extra)[:MAX_TERMS]
    who = label or (f"会{base[0]}的同学" if base else "")
    return {
        "intent_summary": f"找{who}"[:20] if who else "",
        "who": who,
        "terms": terms,
        "primary": primary,
        "too_vague": not terms,
        "source": "rules",
    }


_QUERY_PROMPT = """你是校园协作 App 里「一句话找人」的查询理解器。用户用一句话说想找什么样的人，\
你把它转成检索词，用来匹配别人公开的标签、简介、经历。只输出 JSON 对象，字段：
- intent_summary：不超过 20 字，概括要找什么人，如「找一起吃饭的饭搭子」「找会剪视频的同学」。
- who：不超过 8 字的名词短语，放进「找到 N 位可能合适的___」里读着通顺，如「饭搭子」「会剪视频的同学」「比赛队友」。
- terms：3 到 10 个检索词：原话里的关键词，加同义词、近义说法、相关技能或场景，自然时加英文或软件名。\
例：饭搭子 → 饭搭子、吃饭、美食、探店、约饭；剪视频 → 剪辑、视频剪辑、剪映、Premiere、视频。\
每个词 2 到 10 个字，不要「同学」「人」「靠谱」这类没有内容的词，不要编造原话没提到的方向。
- too_vague：只有完全没说想找什么样的人时才为 true（如「帮我找个人」「找个靠谱的」）。\
饭搭子、学习搭子、球友、一起考研的、做设计的，都算说清楚了，为 false。"""


def _llm_understanding(text: str) -> tuple[dict[str, Any], int]:
    return run_json_task(
        _QUERY_PROMPT,
        {"message": text[:300]},
        lambda _payload: rule_understanding(text),
        timeout=QUERY_TIMEOUT_SECONDS,
        max_tokens=QUERY_MAX_TOKENS,
    )


def understand_query(text: str) -> dict[str, Any]:
    """Summary, search terms and whether the message is too vague to search.

    The model call is bounded by QUERY_TIMEOUT_SECONDS; any failure or timeout
    falls back to the rules without telling the user.
    """

    started = time.perf_counter()
    rules = rule_understanding(text)
    answer: dict[str, Any] = {}
    tokens = 0
    error = ""
    future = _QUERY_POOL.submit(_llm_understanding, text)
    try:
        answer, tokens = future.result(timeout=QUERY_TIMEOUT_SECONDS)
    except FutureTimeout:
        future.cancel()
        error = "timeout"
    except Exception as exc:  # noqa: BLE001 - any model failure → rules
        error = type(exc).__name__
    latency_ms = int((time.perf_counter() - started) * 1000)
    if not isinstance(answer, dict) or answer.get("source") == "rules" or error:
        result = {**rules, "latency_ms": latency_ms, "tokens": 0}
        if error:
            result["fallback_reason"] = error
            logger.info(
                "people query understanding fell back (%s, %d ms)", error, latency_ms
            )
        return result

    llm_terms = [
        term
        for term in (
            _clean_term(item)
            for item in text_list(answer.get("terms"), limit=12, length=40)
        )
        if term
    ]
    cleaned = _norm(text)
    primary = _dedupe(
        rules["primary"] + [t for t in llm_terms if _contains(t, cleaned)]
    )
    terms = _dedupe(primary + llm_terms + rules["terms"])[:MAX_TERMS]
    too_vague = (answer.get("too_vague") is True and not rules["terms"]) or not terms
    summary = " ".join(str(answer.get("intent_summary") or "").split())[:20]
    who = " ".join(str(answer.get("who") or "").split())[:12]
    if not who:
        who = rules["who"] or (
            re.sub(r"^找(?:一位|一个|个|位)?", "", summary) if summary else ""
        )
    logger.info("people query understood by model (%d ms)", latency_ms)
    return {
        "intent_summary": summary or rules["intent_summary"],
        "who": who,
        "terms": [] if too_vague else terms,
        "primary": [] if too_vague else primary,
        "too_vague": too_vague,
        "source": "llm",
        "latency_ms": latency_ms,
        "tokens": tokens,
    }


def _bigrams(text: str) -> set[str]:
    return {text[i : i + 2] for i in range(max(0, len(text) - 1))}


def _term_hit(term: str, text: str) -> int:
    """2: the whole term is in the text; 1: most pieces of a longer CJK term;
    0: no hit."""

    if not text:
        return 0
    if _contains(term, text):
        return 2
    if len(term) >= 3 and not _LATIN_RE.fullmatch(term):
        wanted = _bigrams(term)
        if len(wanted & _bigrams(text)) >= max(2, len(wanted) // 2 + 1):
            return 1
    return 0


_FIELD_WEIGHT = {"tag": 3, "headline": 3, "card": 2, "bio": 2, "public": 2}


def _score(
    terms: list[str],
    fields: list[tuple[str, str, str]],
    primary: frozenset[str] = frozenset(),
) -> tuple[int, list[str]]:
    """fields: (kind, shown text, searchable text). Returns score and reasons.

    Per term the best field counts: field weight × exactness (whole phrase
    beats a partial hit) × 2 for words the user actually said (synonyms 1).
    """

    score = 0
    reasons: list[str] = []
    for term in terms:
        best: tuple[int, str, str] | None = None
        for kind, shown, searchable in fields:
            hit = _term_hit(term, searchable)
            if not hit:
                continue
            value = _FIELD_WEIGHT.get(kind, 1) * hit
            if best is None or value > best[0]:
                best = (value, kind, shown)
        if best is None:
            continue
        value, kind, shown = best
        score += value * (2 if term in primary else 1)
        if kind == "tag":
            reason = f"标签「{shown}」"
        elif kind == "headline":
            reason = f"一句话介绍：{shown}"
        elif kind == "institution":
            reason = f"学校「{shown}」"
        elif kind == "bio":
            reason = f"简介提到「{term}」"
        elif kind == "card":
            reason = f"社群名片提到「{term}」"
        else:
            reason = f"公开经历提到「{term}」"
        if reason not in reasons:
            reasons.append(reason)
    return score, reasons


def _utc(value: Any) -> Any:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def find_people(
    session: Session,
    *,
    user_id: uuid.UUID,
    query: str,
    limit: int = MAX_SHOWN,
    understanding: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """``understanding``: from understand_query (computed here when absent)."""

    understood = understanding or understand_query(query)
    terms = _dedupe(
        [t for t in (_clean_term(x) for x in understood.get("terms") or []) if t]
    )[:MAX_TERMS]
    primary = frozenset(
        t for t in (_clean_term(x) for x in understood.get("primary") or []) if t
    )
    result: dict[str, Any] = {
        "type": "people_search",
        "query": query[:200],
        "terms": terms,
        "intent_summary": str(understood.get("intent_summary") or "")[:20],
        "who": str(understood.get("who") or "")[:12],
        "count": 0,
        "candidates": [],
        "posts": [],
    }
    if not terms:
        return result
    hidden = hidden_author_ids(session, user_id)
    found: dict[uuid.UUID, dict[str, Any]] = {}

    # 1) public pages that allow search and recommendation
    rows = session.exec(
        select(PublicProfile)
        .join(User, col(User.id) == col(PublicProfile.user_id))
        .where(
            PublicProfile.visibility == "PUBLIC",
            col(PublicProfile.search_visible).is_(True),
            col(PublicProfile.recommend_visible).is_(True),
            col(User.tiros_recommendable).is_(True),
            col(User.is_active).is_(True),
            PublicProfile.user_id != user_id,
        )
    ).all()
    for profile in rows:
        if profile.user_id in hidden:
            continue
        tags = session.exec(
            select(PublicProfileTag.text).where(
                PublicProfileTag.user_id == profile.user_id
            )
        ).all()
        _, public_text = matching_profile_text(session, profile.user_id)
        fields = [("tag", tag, _norm(tag)) for tag in tags]
        fields += [
            ("headline", profile.headline, _norm(profile.headline)),
            ("bio", profile.bio, _norm(profile.bio)),
            ("institution", profile.institution, _norm(profile.institution)),
            ("public", public_text, _norm(public_text)),
        ]
        score, reasons = _score(terms, fields, primary)
        if score <= 0:
            continue
        found[profile.user_id] = {
            "score": score,
            "reasons": reasons,
            "profile": profile,
            "community": None,
        }

    # 2) co-members with a published community card
    my_communities = {
        row.id: row.name
        for row in session.exec(
            select(Community)
            .join(
                CommunityMembership,
                col(CommunityMembership.community_id) == col(Community.id),
            )
            .where(
                CommunityMembership.user_id == user_id,
                CommunityMembership.status == "ACTIVE",
                Community.status == "ACTIVE",
                col(Community.allow_tiros).is_(True),
            )
        ).all()
    }
    if my_communities:
        projections = session.exec(
            select(CommunityProfileProjection).where(
                col(CommunityProfileProjection.community_id).in_(list(my_communities)),
                CommunityProfileProjection.status == "PUBLISHED",
                CommunityProfileProjection.user_id != user_id,
            )
        ).all()
        now = utc_now()
        for projection in projections:
            if projection.user_id in hidden:
                continue
            if (
                projection.valid_until is not None
                and _utc(projection.valid_until) <= now
            ):
                continue
            member = session.exec(
                select(CommunityMembership.id).where(
                    CommunityMembership.community_id == projection.community_id,
                    CommunityMembership.user_id == projection.user_id,
                    CommunityMembership.status == "ACTIVE",
                )
            ).first()
            person = session.get(User, projection.user_id)
            if (
                member is None
                or person is None
                or not person.is_active
                or not person.tiros_recommendable
            ):
                continue
            document = _norm(projection_document(projection))
            score, reasons = _score(terms, [("card", document, document)], primary)
            if score <= 0:
                continue
            community_name = my_communities[projection.community_id]
            previous = found.get(projection.user_id)
            if previous is None:
                found[projection.user_id] = {
                    "score": score,
                    "reasons": reasons,
                    "profile": None,
                    "community": community_name,
                    "projection": projection,
                }
            else:
                previous["score"] += 1
                previous["community"] = previous["community"] or community_name
                for reason in reasons:
                    if reason not in previous["reasons"]:
                        previous["reasons"].append(reason)

    ranked = sorted(found.items(), key=lambda item: (-item[1]["score"], str(item[0])))
    shown = ranked[:limit]
    # Identity on the card: only a public page the user may see here.
    pages = visible_public_profiles(
        session, user_id, [uid for uid, _ in shown], recommend=True
    )
    candidates: list[dict[str, Any]] = []
    for uid, item in shown:
        page = pages.get(uid)
        card = item.get("projection")
        person = session.get(User, uid)
        headline = (page.headline if page else "") or (
            card.headline
            if card is not None and "headline" in card.shared_fields
            else ""
        )
        reasons = list(item["reasons"][:2])
        if item["community"]:
            reasons.append(f"同在「{item['community']}」")
        candidates.append(
            {
                "user_id": str(uid),
                "name": (page.display_name if page else None)
                or (person.full_name if person else None)
                or "同学",
                "handle": page.handle if page else None,
                "avatar_media_id": (
                    str(page.avatar_media_id) if page and page.avatar_media_id else None
                ),
                "headline": headline or None,
                "institution": (page.institution or None) if page else None,
                "reasons": reasons,
            }
        )
    result["count"] = len(ranked)
    result["candidates"] = candidates
    result["posts"] = _find_matching_posts(
        session,
        user_id=user_id,
        terms=terms,
        primary=primary,
        limit=3,
    )
    return result


def _find_matching_posts(
    session: Session,
    *,
    user_id: uuid.UUID,
    terms: list[str],
    primary: frozenset[str],
    limit: int = 3,
) -> list[dict[str, Any]]:
    """Find visible published posts carrying supply/demand signals that match the query."""
    from app.content.models import Post
    from app.content.service import names_for, visible_posts
    from app.content.supply_demand import post_supply_demand_view

    viewer = session.get(User, user_id)
    if viewer is None or not terms:
        return []
    rows = session.exec(
        visible_posts(session, viewer)
        .where(Post.author_id != user_id)
        .order_by(col(Post.created_at).desc(), col(Post.id).desc())
        .limit(200)
    ).all()
    if not rows:
        return []
    scored_posts: list[tuple[int, Post, dict[str, Any] | None, list[str]]] = []
    for post in rows:
        body = (post.body or "").strip()
        if not body:
            continue
        sd = post_supply_demand_view(body, post.content_json)
        fields: list[tuple[str, str, str]] = []
        if sd:
            for tag in list(sd.get("seeking") or []) + list(sd.get("offering") or []):
                fields.append(("tag", str(tag), _norm(str(tag))))
        fields.append(("bio", body[:240], _norm(body)))
        score, reasons = _score(terms, fields, primary)
        if score <= 0:
            continue
        # Require either an explicit supply-demand signal or a primary term match
        # so random casual chatter does not pollute matching results.
        if sd is None and not any(_term_hit(t, _norm(body)) > 0 for t in primary):
            continue
        if sd is not None:
            score += 4
        scored_posts.append((score, post, sd, reasons))
    if not scored_posts:
        return []
    scored_posts.sort(key=lambda item: (-item[0], str(item[1].id)))
    chosen = scored_posts[:limit]
    names = names_for(session, user_id, {item[1].author_id for item in chosen})
    out: list[dict[str, Any]] = []
    for _, post, sd, reasons in chosen:
        author_name, author_page = names.get(post.author_id, ("同学", None))
        snippet = " ".join((post.body or "").split())
        if len(snippet) > 96:
            snippet = f"{snippet[:95]}…"
        out.append(
            {
                "post_id": str(post.id),
                "author_id": str(post.author_id),
                "author_name": author_name,
                "author_handle": author_page.handle if author_page else None,
                "author_avatar_media_id": (
                    str(author_page.avatar_media_id)
                    if author_page and author_page.avatar_media_id
                    else None
                ),
                "snippet": snippet,
                "seeking": list((sd or {}).get("seeking") or [])[:4],
                "offering": list((sd or {}).get("offering") or [])[:4],
                "summary": str((sd or {}).get("summary") or "")[:36],
                "reasons": reasons[:2],
            }
        )
    return out


# Only when the message names no kind of person at all (帮我找个人).
CLARIFY_REPLY = "想找什么样的人？说一句就行，比如会剪视频的、饭搭子、一起备赛的队友。"


def people_reply(result: dict[str, Any]) -> str:
    who = str(result.get("who") or "").strip()
    if not who:
        terms = result.get("terms") or []
        who = f"和「{terms[0]}」相关的人" if terms else "人"
    count = int(result.get("count") or 0)
    posts = result.get("posts") or []
    post_count = len(posts) if isinstance(posts, list) else 0
    if count == 0:
        if post_count > 0:
            return (
                f"主页名片里暂时没搜到{who}，但发现里有 {post_count} 条相关的供需/招募帖，"
                "可以直接看帖或联系作者："
            )
        return (
            f"还没找到合适的{who}。现在用的人还不多，可以把需求发出去，"
            "有合适的人我再告诉你。"
        )
    suffix = f"（另附 {post_count} 条相关供需帖）" if post_count > 0 else ""
    if count > len(result.get("candidates") or []):
        return f"找到 {count} 位可能合适的{who}{suffix}，先给你看最合适的几位："
    return f"找到 {count} 位可能合适的{who}{suffix}："
