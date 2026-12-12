"""Sensitive personal information the agent must not propose to remember.

Memory and profile proposals whose text contains a mainland ID-card number,
a bank-card-like number, a phone number, or one of SENSITIVE_KEYWORDS
(health, religion, sexual orientation, political affiliation, precise home
address) are dropped before they are stored.
"""

import re
from typing import Any

# One list, Chinese and English; matched case-insensitively. English words
# match whole words only.
SENSITIVE_KEYWORDS: tuple[str, ...] = (
    # health / medical conditions
    "病史",
    "患有",
    "确诊",
    "抑郁症",
    "焦虑症",
    "精神疾病",
    "艾滋病",
    "怀孕",
    "残疾",
    "medical history",
    "diagnosed with",
    "depression",
    "pregnant",
    "disability",
    "hiv",
    # religion
    "宗教信仰",
    "基督徒",
    "穆斯林",
    "佛教徒",
    "religion",
    "religious belief",
    "christian",
    "muslim",
    "buddhist",
    # sexual orientation
    "性取向",
    "同性恋",
    "双性恋",
    "跨性别",
    "sexual orientation",
    "gay",
    "lesbian",
    "bisexual",
    "transgender",
    # political affiliation
    "政治面貌",
    "党员",
    "political affiliation",
    "party member",
    # precise home address
    "家庭住址",
    "住址",
    "门牌号",
    "详细地址",
    "home address",
    "street address",
)

ID_CARD = re.compile(r"(?<![0-9A-Za-z])[1-9]\d{16}[0-9Xx](?![0-9A-Za-z])")
BANK_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){15,18}\d(?!\d)")
URL = re.compile(r"https?://\S+", re.IGNORECASE)  # long ids in links are not cards
PHONE = re.compile(
    r"(?<!\d)(?:\+?86[ -]?)?1[3-9]\d[ -]?\d{4}[ -]?\d{4}(?!\d)"  # mobile
    r"|(?<!\d)0\d{2,3}-\d{7,8}(?!\d)"  # landline with area code
)


def _keyword_pattern() -> re.Pattern[str]:
    parts = []
    for word in SENSITIVE_KEYWORDS:
        escaped = re.escape(word)
        parts.append(rf"\b{escaped}\b" if word.isascii() else escaped)
    return re.compile("|".join(parts), re.IGNORECASE)


KEYWORDS = _keyword_pattern()


def _texts(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, bool) or value is None:
        return []
    if isinstance(value, int | float):
        return [str(value)]
    if isinstance(value, dict):
        return [
            text for key, item in value.items() for text in _texts(key) + _texts(item)
        ]
    if isinstance(value, list | tuple | set):
        return [text for item in value for text in _texts(item)]
    return [str(value)]


def sensitive_kind(content: Any) -> str | None:
    """Which kind of sensitive information ``content`` holds, or None."""

    text = URL.sub(" ", "\n".join(_texts(content)))
    if ID_CARD.search(text):
        return "id_number"
    if BANK_CARD.search(text):
        return "bank_card"
    if PHONE.search(text):
        return "phone"
    if KEYWORDS.search(text):
        return "sensitive_keyword"
    return None
