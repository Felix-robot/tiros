"""Extract structured supply-and-demand signals from serious collaboration posts.

Casual posts cost 0 tokens and return ``None``. Posts that recruit teammates,
seek collaborators/resources, or offer skills/services get structured
``{"seeking": [...], "offering": [...], "summary": "..."}`` metadata so:
1. Feed & post detail render an actionable supply-demand bar ("我能对接");
2. Tiro's ``find_people`` searches matching visible posts alongside profiles.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from typing import Any

from app.llm.tasks import run_json_task, text_list

logger = logging.getLogger(__name__)

_SEEK_TRIGGER = re.compile(
    r"(?:招募|诚招|急招|招人|招个|招一位|招一名|寻找|在找|想找|急寻|求推荐|求一位|求个|"
    r"缺一位|缺一名|缺个|还缺|差一位|差个|组队|找队友|找合伙人|找搭档|寻合作|需要一位|需要一个)",
    re.IGNORECASE,
)
_OFFER_TRIGGER = re.compile(
    r"(?:可提供|能提供|可以提供|承接|接单|可接|免费帮|公益帮|擅长并可|有闲置|可对接资源|提供技术支持)",
    re.IGNORECASE,
)

# Canonical skill / role dictionary for fast deterministic extraction (covers
# pre-existing posts on read in <0.2 ms and serves as LLM fallback).
_SKILL_CATALOG: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("小程序开发", ("小程序", "微信小程序", "uniapp", "taro")),
    ("前端开发", ("前端", "react", "vue", "网页开发", "h5开发", "typescript")),
    ("后端开发", ("后端", "服务端", "golang", "java", "django", "fastapi", "python后端")),
    ("全栈开发", ("全栈", "独立开发", "mvp开发")),
    ("App开发", ("app开发", "ios开发", "安卓开发", "flutter", "react native")),
    ("AI与算法", ("大模型", "agent", "机器学习", "深度学习", "算法", "llm", "aigc", "comfyui")),
    ("UI/视觉设计", ("ui", "ux", "视觉设计", "平面设计", "海报", "美工", "figma")),
    ("视频与剪辑", ("视频剪辑", "剪辑", "剪视频", "拍摄", "摄影", "编导")),
    ("产品经理", ("产品经理", "产品设计", "原型设计", "需求分析")),
    ("财务与合规", ("财务", "会计", "记账", "报税", "财税", "法务", "合规", "股权")),
    ("新媒体与运营", ("新媒体", "小红书", "公众号", "抖音", "社群运营", "内容运营", "用户增长", "文案")),
    ("市场与推广", ("市场推广", "校园推广", "校园大使", "地推", "商务", "bd", "渠道", "销售")),
    ("硬件与机器人", ("嵌入式", "硬件", "单片机", "stm32", "ros", "机器人", "机械设计", "3d打印")),
    ("融资与商业计划", ("融资", "投资人", "bp", "商业计划书", "路演")),
    ("竞赛组队", ("挑战杯", "互联网+", "数学建模", "数模", "大创", "黑客松", "hackathon")),
)

_CLAUSE_SPLIT = re.compile(r"[。！？!?\n；;]+")
_PROMPT = """你是社群协作平台 Tiros 的「帖子供需提取器」。判断这条帖子是不是正经的找人/组队/求助/资源对接/提供技能帖。
如果是日常闲聊、吐槽、纯分享心情且没有任何合作或供需意图，输出 {"serious": false, "seeking": [], "offering": [], "summary": ""}。
如果包含找人、招募、寻合作、求资源或提供技能/资源：
- serious: true
- seeking: 帖子作者正在找的角色/技能/资源标签数组（1-4个，每个2-10字，例如 ["小程序开发", "财务"]）
- offering: 帖子作者能提供的技能/服务/资源标签数组（0-4个，每个2-10字）
- summary: 18字以内概括供需重点（如「项目招募小程序开发与财务伙伴」）
只输出合法 JSON 对象。"""


def _norm(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "").casefold()


def has_supply_demand_signal(body: str) -> bool:
    text = (body or "").strip()
    if len(text) < 12:
        return False
    return bool(_SEEK_TRIGGER.search(text) or _OFFER_TRIGGER.search(text))


def _match_catalog_tags(segment: str) -> list[str]:
    norm = _norm(segment)
    hits: list[str] = []
    for label, keywords in _SKILL_CATALOG:
        if any(kw in norm for kw in keywords) and label not in hits:
            hits.append(label)
    return hits


def rule_extract_post_supply_demand(body: str) -> dict[str, Any] | None:
    """Deterministic zero-latency extractor (also used lazily on older posts)."""
    if not has_supply_demand_signal(body):
        return None
    seeking: list[str] = []
    offering: list[str] = []
    for clause in _CLAUSE_SPLIT.split(body):
        clause = clause.strip()
        if not clause:
            continue
        tags = _match_catalog_tags(clause)
        if _OFFER_TRIGGER.search(clause) and not _SEEK_TRIGGER.search(clause):
            for t in tags:
                if t not in offering:
                    offering.append(t)
        elif _SEEK_TRIGGER.search(clause):
            for t in tags:
                if t not in seeking:
                    seeking.append(t)
    # Whole-post fallback if triggers and skill nouns were in adjacent sentences
    if not seeking and not offering:
        all_tags = _match_catalog_tags(body)
        if _SEEK_TRIGGER.search(body):
            seeking = all_tags[:4]
        elif _OFFER_TRIGGER.search(body):
            offering = all_tags[:4]
    seeking = seeking[:4]
    offering = offering[:4]
    if not seeking and not offering:
        # Still a clear recruiting/collaboration post even without a preset tag
        if _SEEK_TRIGGER.search(body):
            seeking = ["合作伙伴"]
        elif _OFFER_TRIGGER.search(body):
            offering = ["资源与技能对接"]
        else:
            return None
    summary_parts: list[str] = []
    if seeking:
        summary_parts.append(f"在找 {' / '.join(seeking[:3])}")
    if offering:
        summary_parts.append(f"可提供 {' / '.join(offering[:2])}")
    return {
        "seeking": seeking,
        "offering": offering,
        "summary": " · ".join(summary_parts)[:36],
        "source": "rules",
    }


def extract_post_supply_demand(
    body: str, *, use_llm: bool = True
) -> dict[str, Any] | None:
    """Extract structured supply/demand on post creation (bounded 3.5s LLM + rule fallback)."""
    if not has_supply_demand_signal(body):
        return None
    fallback = rule_extract_post_supply_demand(body)
    if not use_llm:
        return fallback
    try:
        answer, _ = run_json_task(
            _PROMPT,
            {"post": body[:1200]},
            lambda _p: {"serious": bool(fallback), **(fallback or {})},
            timeout=3.5,
            max_tokens=180,
            temperature=0.1,
        )
    except Exception:
        logger.info("post supply_demand extraction fell back to rules", exc_info=True)
        return fallback
    if not isinstance(answer, dict):
        return fallback
    if answer.get("serious") is False:
        return None
    seeking = [
        " ".join(x.split())[:12]
        for x in text_list(answer.get("seeking"), limit=4, length=16)
        if " ".join(x.split())
    ]
    offering = [
        " ".join(x.split())[:12]
        for x in text_list(answer.get("offering"), limit=4, length=16)
        if " ".join(x.split())
    ]
    if not seeking and not offering:
        return fallback
    summary = " ".join(str(answer.get("summary") or "").split())[:36]
    if not summary:
        bits: list[str] = []
        if seeking:
            bits.append(f"在找 {' / '.join(seeking[:3])}")
        if offering:
            bits.append(f"可提供 {' / '.join(offering[:2])}")
        summary = " · ".join(bits)[:36]
    return {
        "seeking": seeking,
        "offering": offering,
        "summary": summary,
        "source": "llm",
    }


def post_supply_demand_view(
    body: str, content_json: dict[str, object] | None
) -> dict[str, Any] | None:
    """Return persisted supply_demand if present, else fast rule extraction for older posts."""
    if isinstance(content_json, dict):
        stored = content_json.get("supply_demand")
        if isinstance(stored, dict) and (
            stored.get("seeking") or stored.get("offering")
        ):
            return stored
    return rule_extract_post_supply_demand(body)
