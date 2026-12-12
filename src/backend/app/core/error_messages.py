"""Short Chinese details for common user-facing errors.

The problem+json handler uses them when an error's own message is not Chinese
(the client hides non-Chinese details). Codes stay as they are; add an entry
here instead of rewording messages across the code base.
"""

import re

_CJK = re.compile(r"[一-鿿]")

VERSION_CHANGED = "内容已被修改，请刷新后重试"

BY_CODE: dict[str, str] = {
    # editing with a stale version / If-Match
    "VERSION_CONFLICT": VERSION_CHANGED,
    "IF_MATCH_REQUIRED": "请刷新后重试",
    "INVALID_ETAG": "请刷新后重试",
    "COMMUNITY_VERSION_MISMATCH": VERSION_CHANGED,
    "COMMUNITY_SETTING_VERSION_MISMATCH": VERSION_CHANGED,
    "CONTACT_VERSION_MISMATCH": VERSION_CHANGED,
    "JOIN_REQUEST_VERSION_MISMATCH": VERSION_CHANGED,
    "MESSAGE_VERSION_CHANGED": VERSION_CHANGED,
    "MESSAGE_VERSION_MISMATCH": VERSION_CHANGED,
    "POST_VERSION_MISMATCH": VERSION_CHANGED,
    "PUBLIC_PROFILE_VERSION_MISMATCH": VERSION_CHANGED,
    "PRIVACY_VERSION_MISMATCH": VERSION_CHANGED,
    "REPORT_VERSION_MISMATCH": VERSION_CHANGED,
    # agent
    "SESSION_RUN_PENDING": "上一条还在处理中，请稍候",
    "QUEUE_UNAVAILABLE": "服务暂时不可用，请稍后重试",
    # not found
    "COMMUNITY_NOT_FOUND": "群聊不存在或已解散",
    "ROOM_NOT_FOUND": "聊天室不存在或已关闭",
    "MEMBERSHIP_NOT_FOUND": "你不在这个群聊里",
    "MESSAGE_NOT_FOUND": "消息不存在或已删除",
    "REPLY_NOT_FOUND": "回复的消息不存在或已删除",
    "CONVERSATION_NOT_FOUND": "会话不存在",
    "CONNECTION_NOT_FOUND": "邀请不存在或已失效",
    "CONTACT_NOT_FOUND": "联系人不存在",
    "CONTACT_TARGET_NOT_FOUND": "没有找到这个用户",
    "USER_NOT_FOUND": "用户不存在",
    "POST_NOT_FOUND": "帖子不存在或已删除",
    "COMMENT_NOT_FOUND": "评论不存在或已删除",
    "PUBLIC_PROFILE_NOT_FOUND": "主页不存在或未公开",
    "MEDIA_NOT_FOUND": "文件不存在或已删除",
    "INVITE_NOT_FOUND": "邀请码无效或已过期",
    "JOIN_REQUEST_NOT_FOUND": "入群申请不存在",
    "REQUEST_NOT_FOUND": "需求不存在或已关闭",
    "OFFER_NOT_FOUND": "服务不存在或已下架",
    "MATCH_RUN_NOT_FOUND": "匹配记录不存在",
    "CANDIDATE_NOT_FOUND": "匹配结果不存在",
    "TAG_NOT_FOUND": "标签不存在",
    "REPORT_NOT_FOUND": "举报不存在",
    # conflicts and refusals
    "CONTACT_REQUEST_EXISTS": "已经发过联系人申请了",
    "CONNECTION_NOT_ACCEPTED": "对方还没有接受邀请",
    "INVALID_CONNECTION_STATE": "邀请状态已变化，请刷新后重试",
    "IDEMPOTENCY_CONFLICT": "重复提交，请刷新后重试",
    "POST_IDEMPOTENCY_CONFLICT": "重复提交，请刷新后重试",
    "COMMENT_IDEMPOTENCY_CONFLICT": "重复提交，请刷新后重试",
    "ROOM_NAME_TAKEN": "已有同名聊天室",
    "COMMUNITY_SLUG_TAKEN": "这个群号已被使用",
    "HANDLE_TAKEN": "这个用户名已被使用",
    "TAG_CONFLICT": "标签已存在",
    "TAG_EMPTY": "标签不能为空",
    "MEMBER_MUTED": "你已被禁言",
    "USER_BLOCKED": "你们之间有屏蔽，无法操作",
    "ANNOUNCEMENT_POST_FORBIDDEN": "只有管理员可以在这里发言",
    "MESSAGE_NOT_EDITABLE": "这条消息不能再编辑",
    "CHAT_NOT_OPEN": "请等待对方回复后再发送",
    "CHAT_UNAVAILABLE": "暂时无法发起聊天",
    "OFFER_CAPACITY_FULL": "名额已满",
    "OFFER_EXPIRED": "服务已过期",
    "OFFER_UNAVAILABLE": "服务暂不可用",
    "OFFER_NOT_VISIBLE": "服务不存在或已下架",
    "REQUEST_EXPIRED": "需求已过期",
    "REQUEST_NOT_OPEN": "只有发布中的需求可以匹配",
    "INVITATION_NOT_ALLOWED": "对方暂不接受邀请",
    "RECOMMENDATION_DISABLED": "对方暂不接受推荐",
    "SELF_REPORT_NOT_ALLOWED": "不能举报自己的内容",
    "REPORT_ALREADY_RESOLVED": "举报已处理",
    "REPLY_HISTORY_PRIVATE": "对方未公开回复记录",
    "SEARCH_QUERY_EMPTY": "请输入搜索内容",
    "TOPIC_INVALID": "话题无效",
    # media
    "MEDIA_UPLOAD_EXPIRED": "上传已过期，请重新选择文件",
    "MEDIA_QUOTA_EXCEEDED": "上传的文件太多了，请稍后再试",
    "MEDIA_TYPE_MISMATCH": "不支持这种文件类型",
    "MEDIA_TOO_LARGE": "文件太大",
    "MEDIA_INVALID_IMAGE": "图片无法识别，请换一张",
    "MEDIA_INVALID_FILE": "文件无法识别或含有不安全内容",
    "MEDIA_TOKEN_INVALID": "上传已失效，请重新选择文件",
    "MEDIA_HASH_MISMATCH": "文件上传不完整，请重试",
    "MEDIA_MALWARE_DETECTED": "文件未通过安全检查",
    "MEDIA_SCANNER_UNAVAILABLE": "文件检查暂时不可用，请稍后重试",
}

# Errors raised with a plain English string (no code).
BY_TEXT: dict[str, str] = {
    "Not enough permissions": "没有权限执行此操作",
    "The user doesn't have enough privileges": "没有权限执行此操作",
    "Agent session not found": "对话不存在或已删除",
    "Agent run not found": "这次回复不存在",
    "Match run not found": "匹配记录不存在",
    "Match candidate not found": "匹配结果不存在",
    "Connection not found": "邀请不存在或已失效",
    "Memory not found": "记忆不存在",
    "Memory proposal not found": "记忆建议不存在",
    "Approval not found": "确认请求不存在",
    "Notification not found": "通知不存在",
    "Invalid cursor": "分页参数无效，请刷新后重试",
    "Incorrect email or password": "邮箱或密码不正确",
    "Incorrect password": "密码不正确",
    "Inactive user": "账号已停用",
    "Invalid token": "链接无效或已过期",
    "User not found": "用户不存在",
}


def chinese_detail(code: str, message: str) -> str:
    """The message when it is already Chinese, else a known Chinese one."""
    if _CJK.search(message):
        return message
    return BY_CODE.get(code) or BY_TEXT.get(message) or message
