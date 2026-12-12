"""Preset tag library (Tiros 产品文档包 附录 B, 80 tags, AI-drafted).

Product still reviews the wording; changing the lists here is the only code
change needed. Custom tags are allowed in addition to these.
"""

DIRECTION_TAGS: tuple[str, ...] = (
    "AI 应用", "教育", "消费品", "智能硬件", "校园服务", "社交", "电商",
    "内容创作", "效率工具", "医疗健康", "金融科技", "文创设计", "游戏",
    "公益与社会创新", "绿色低碳", "乡村振兴", "出行", "餐饮", "体育运动",
    "企业服务", "跨境出海", "数据与自动化", "开源", "机器人", "先进制造",
    "文旅", "短视频与影视", "科研成果转化",
)  # fmt: skip

SKILL_TAGS: tuple[str, ...] = (
    "产品设计", "用户研究", "需求分析", "UI 设计", "交互设计", "品牌视觉",
    "前端开发", "后端开发", "移动端开发", "小程序开发", "全栈开发",
    "算法与大模型", "数据分析", "嵌入式", "硬件设计", "3D 建模", "视频剪辑",
    "文案写作", "新媒体运营", "社群运营", "校园推广", "用户增长", "市场调研",
    "商业计划书", "路演表达", "融资与财务", "法务与合规", "供应链",
    "销售与商务拓展", "项目管理", "英语与翻译", "摄影摄像",
)  # fmt: skip

IDENTITY_TAGS: tuple[str, ...] = (
    "创业探索中", "有想法待验证", "已有项目", "跨校合作", "学生干部",
    "在校本科生", "硕士在读", "博士在读", "校友", "创业社团成员", "竞赛选手",
    "黑客松参与者", "有实习经历", "有创业经验", "全职创业", "兼职创业",
    "导师或顾问", "留学生", "社群主理人", "愿意分享经验",
)  # fmt: skip

TAG_GROUPS: dict[str, tuple[str, ...]] = {
    "DIRECTION": DIRECTION_TAGS,
    "SKILL": SKILL_TAGS,
    "IDENTITY": IDENTITY_TAGS,
}
PRESET_TAGS: frozenset[str] = frozenset(
    tag for group in TAG_GROUPS.values() for tag in group
)
assert len(PRESET_TAGS) == 80, len(PRESET_TAGS)
