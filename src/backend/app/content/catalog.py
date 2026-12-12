from sqlmodel import Session, select

from app.content.models import Channel

DEFAULT_CHANNELS = (
    ("design", "设计", "专业", "界面、视觉、品牌和空间设计的作品与讨论。"),
    ("product", "产品", "专业", "做产品的人聊需求、取舍和上线后的事。"),
    ("ai", "AI 应用", "专业", "用大模型做出来的小工具和真实踩坑。"),
    ("code", "编程", "专业", "前端、后端、算法，代码和经验。"),
    ("photo", "摄影", "兴趣", "手机或相机拍的照片，不限题材。"),
    ("film", "电影", "兴趣", "最近看了什么，值不值得看。"),
    ("read", "阅读", "兴趣", "读书笔记和书单。"),
    ("music", "音乐", "兴趣", "在听的、在写的、在练的。"),
    ("sport", "运动", "生活", "跑步、球类、健身，约练和记录。"),
    ("campus-life", "校园生活", "生活", "校园活动、搭子与日常交流"),
)


def ensure_default_channels(session: Session) -> None:
    existing = {channel.slug: channel for channel in session.exec(select(Channel)).all()}
    for slug, name, category, description in DEFAULT_CHANNELS:
        if slug not in existing:
            session.add(Channel(slug=slug, name=name, category=category,
                                description=description))
        elif (slug == "campus-life" and existing[slug].name == name and
              existing[slug].description == description and
              existing[slug].category == "GENERAL"):
            existing[slug].category = category
            session.add(existing[slug])
    session.commit()
