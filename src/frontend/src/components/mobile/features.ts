/**
 * 本期产品范围（产品文档包 4.3、第二轮确认表、C-5）。后端对应开关默认关闭：
 * 入群审核、仅管理员可邀请、添加联系人、群文件、群类型。界面上不出现这些入口，
 * 不给点了没反应的按钮。产品以后打开时，前后端开关一起改。
 */
export const FEATURES = {
  joinApproval: false,
  invitePolicy: false,
  contactRequests: false,
  groupFiles: false,
  groupKinds: false,
} as const
