"""The built-in sticker packs the server accepts in {"type": "sticker", "pack": ..., "id": ...} messages.

Kept in step with the frontend tables (frontend/src/tiros/stickers/*Data.ts, written by dev/stickers/*.py);
tests/stickers/test_stickers.py checks that they match.
"""

# 「Tiro」 mascot pack: id -> caption
TIRO: dict[str, str] = {
    "ok": "收到",
    "go": "冲",
    "yay": "好耶",
    "latenight": "熬夜中",
    "confused": "懵",
    "heart": "比心",
    "thanks": "谢谢",
    "night": "晚安",
    "there": "在吗",
    "lol": "哈哈哈",
    "please": "拜托",
    "bye": "溜了",
}

# Open-source emoji (Noto animated / Fluent 3D), by codepoint in Noto's file naming
EMOJI: frozenset[str] = frozenset({
    "1f600", "1f603", "1f604", "1f601", "1f606", "1f605", "1f602", "1f923", "1f60a", "1f607", "1f642", "1f643",
    "1f609", "1f60c", "1f60d", "1f970", "1f618", "1f60b", "1f61b", "1f92a", "1f60e", "1f913", "1f929", "1f973",
    "1f60f", "1f612", "1f644", "1f62c", "1f914", "1f92d", "1f92b", "1f971", "1f634", "1f62a", "1f975", "1f976",
    "1f92f", "1f635_200d_1f4ab", "1f633", "1f97a", "1f622", "1f62d", "1f624", "1f620", "1f621", "1f631",
    "1f628", "1f630", "1f613", "1f629", "1f62b", "1f610", "1f611", "1f636", "1fae0", "1fae1", "1fae3", "1f917",
    "1f480", "1f47b", "1f648", "1f972", "1f44d", "1f44e", "1f44f", "1f64f", "1f64c", "1f44b", "1f44c",
    "270c_fe0f", "1f91e", "1f91d", "1f4aa", "1f918", "1f919", "1faf6", "1f483", "1f440", "1faf0", "2764_fe0f",
    "1f9e1", "1f49b", "1f49a", "1f499", "1f49c", "1f494", "1f496", "1f495", "1f497", "2764_fe0f_200d_1f525",
    "1f389", "1f38a", "1f382", "1f381", "1f388", "2728", "1f525", "1f4af", "1f3c6", "1f31f", "2b50", "1f355",
    "1f354", "1f35c", "1f942", "2615", "1f9cb", "1f4da", "1f4bb", "1f4a1", "1f4c8", "23f0", "1f680", "1f3af",
    "2705", "274c", "2753", "2757", "1f9e0", "1f4a5", "1f4a9", "1f43c",
})

PACKS: dict[str, frozenset[str]] = {
    "tiro": frozenset(TIRO),
    "emoji": EMOJI,
}
