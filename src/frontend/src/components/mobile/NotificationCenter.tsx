import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import { NotificationsService } from "@/client"
import { Top } from "./Controls"
import type { Nav } from "./Social"

const labels: Record<string, string> = {
  "INVITATION_SENT": "收到协作邀请",
  "introduction.accepted": "协作邀请已接受",
  "direct_message.created": "收到私信",
  "message.created": "收到群消息",
  "post.commented": "有人评论了你的帖子",
  "post.replied": "有人回复了你的评论",
  "community.join_requested": "收到入群申请",
  "community.join_approved": "入群申请已通过",
  "community.join_rejected": "入群申请未通过",
  "contact.requested": "收到联系人申请",
  "contact.accepted": "联系人申请已接受",
  "contact.declined": "联系人申请未通过",
  "contact.removed": "联系人已移除",
}

export function NotificationCenter({ owner, back, go }: { owner: string; back: () => void; go: Nav }) {
  const cache = useQueryClient()
  const [problem, setProblem] = useState("")
  const notices = useQuery({
    queryKey: ["notifications", owner],
    queryFn: async () => (await NotificationsService.listMyNotifications()).data,
    refetchInterval: 5000,
  })
  const preferences = useQuery({
    queryKey: ["notification-preferences", owner],
    queryFn: async () => (await NotificationsService.listPreferences()).data,
  })
  const read = useMutation({
    mutationFn: async (id: string) => NotificationsService.markRead({ path: { notification_id: id } }),
    onSuccess: () => void cache.invalidateQueries({ queryKey: ["notifications", owner] }),
    onError: () => setProblem("标记已读失败，请重试。"),
  })
  const toggle = useMutation({
    mutationFn: async ({ eventType, enabled }: { eventType: string; enabled: boolean }) =>
      NotificationsService.setPreference({ path: { event_type: eventType }, body: { enabled } }),
    onSuccess: () => void cache.invalidateQueries({ queryKey: ["notification-preferences", owner] }),
    onError: () => setProblem("通知偏好保存失败，请重试。"),
  })
  function destination(eventType: string): "social" | "discover" {
    return eventType.startsWith("post.") ? "discover" : "social"
  }
  return <>
    <Top title="站内通知" back={back} />
    <section className="ti-scroll notification-center">
      {notices.isError && <p role="status">通知加载失败。<button onClick={() => void notices.refetch()}>重试</button></p>}
      {notices.isLoading && <p>正在加载通知…</p>}
      {notices.data?.length === 0 && <p>暂无通知</p>}
      {notices.data?.map((notice) => <button key={notice.id} className="notification-row" onClick={async () => {
        try {
          await read.mutateAsync(notice.id)
          if (notice.event_type === "message.created") go("community-chat", notice.resource_id)
          else if (notice.target_kind === "contact_chat" && notice.target_id) go("contact-chat", notice.target_id)
          else if (notice.target_kind === "connection_chat" && notice.target_id) go("connection-chat", notice.target_id)
          else go(destination(notice.event_type))
        } catch { /* Error is shown by the mutation. */ }
      }}>
        <span><strong>{labels[notice.event_type] ?? "新通知"}</strong><small>{new Date(notice.created_at).toLocaleString("zh-CN")}</small></span>
        <small>{notice.read_at ? "已读" : "未读"}</small>
      </button>)}
      <h2>通知偏好</h2>
      {preferences.isError && <p role="status">通知偏好加载失败。<button onClick={() => void preferences.refetch()}>重试</button></p>}
      {Object.entries(labels).map(([eventType, label]) => <label key={eventType} className="notification-preference">
        <span>{label}</span>
        <input type="checkbox" checked={preferences.data?.find((item) => item.event_type === eventType)?.enabled ?? true}
          disabled={toggle.isPending || preferences.isLoading || preferences.isError}
          onChange={(event) => void toggle.mutateAsync({ eventType, enabled: event.target.checked })} />
      </label>)}
      {problem && <p role="status">{problem}</p>}
    </section>
  </>
}
