/* 权限与记忆 (V9 perms) and 通知 (V9 notif).
   perms: memory is always private; the two switches decide whether Tiros may use memory and page tags when it
   finds people (AgentPreference.use_memory / use_public_tags, If-Match). Device permissions are the browser's own:
   only the camera is used in this release (扫一扫); photos and files are picked one at a time in the system chooser.
   notif: per-event switches (NotificationPreference) for what lands in Tiros' in-app notifications. This release has
   no system push, so V9's 显示消息内容 / 震动 / 声音 switches would change nothing and are left out. */
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useEffect, useState } from "react"
import { NotificationsService } from "@/client"
import { Ico } from "../../core/icons"
import { ErrorBlank, Loading, NavBar, TRow } from "../../core/kit"
import { toast } from "../../core/layers"
import { errText, pk } from "../contacts/people"
import { savePreference, usePreference } from "../tiros/data"
import "./settings.css"

/* ---------------- 权限与记忆 ---------------- */
type CamState = "granted" | "denied" | "prompt" | "unsupported" | "unknown"
const CAM_LABEL: Record<CamState, string> = {
  granted: "已允许",
  denied: "已拒绝",
  prompt: "未授权",
  unsupported: "不可用",
  unknown: "使用时询问",
}

function useCameraState(): [CamState, () => void] {
  const [st, setSt] = useState<CamState>(() =>
    typeof navigator.mediaDevices?.getUserMedia === "function"
      ? "unknown"
      : "unsupported",
  )
  useEffect(() => {
    let status: PermissionStatus | null = null
    const read = () => status && setSt(status.state as CamState)
    navigator.permissions
      ?.query({ name: "camera" as PermissionName })
      .then((s) => {
        status = s
        read()
        s.addEventListener("change", read)
      })
      .catch(() => {
        /* this browser does not report the camera permission: stays 使用时询问 */
      })
    return () => status?.removeEventListener("change", read)
  }, [])
  const ask = async () => {
    if (st === "unsupported") return toast("这个浏览器不能使用相机")
    if (st === "granted") return toast("已允许使用相机", "check")
    if (st === "denied")
      return toast("相机已被拒绝，请在浏览器的网站设置里重新允许")
    try {
      const s = await navigator.mediaDevices.getUserMedia({ video: true })
      for (const t of s.getTracks()) t.stop()
      setSt("granted")
      toast("已允许使用相机", "check")
    } catch {
      setSt("denied")
      toast("没有得到相机权限")
    }
  }
  return [st, () => void ask()]
}

export function PermsScreen() {
  const qc = useQueryClient()
  const pref = usePreference()
  const [cam, askCam] = useCameraState()
  const save = async (patch: {
    use_memory?: boolean
    use_public_tags?: boolean
  }) => {
    try {
      await savePreference(qc, patch)
      if (patch.use_memory !== undefined)
        void qc.invalidateQueries({ queryKey: pk.insights })
    } catch (e) {
      toast(errText(e))
    }
  }
  const d = pref.data
  return (
    <>
      <NavBar t="权限与记忆" />
      <div className="scroll set-scroll">
        <div className="cap">记忆</div>
        <div className="glist set">
          <div className="row">
            <span className="gi">
              <Ico n="lock" />
            </span>
            <span className="tx">
              <b>记忆只有你能看到</b>
              <small>记忆不会出现在你的主页，也不会展示给任何人</small>
            </span>
          </div>
          {d ? (
            <TRow
              t="Tiro 用记忆帮我找人"
              sub="不想要个性化推荐就关掉：关闭后，找人时不参考你的记忆，也不再生成「Tiro 眼中的你」"
              on={d.use_memory}
              onChange={(on) => void save({ use_memory: on })}
            />
          ) : null}
        </div>
        <div className="cap">主页标签</div>
        <div className="glist set">
          {d ? (
            <TRow
              t="Tiro 用主页标签帮我找人"
              sub="不想要个性化推荐就关掉：关闭后，找人和搜索结果的排序不参考你的主页标签"
              on={d.use_public_tags}
              onChange={(on) => void save({ use_public_tags: on })}
            />
          ) : pref.isError ? (
            <ErrorBlank error={pref.error} retry={() => void pref.refetch()} />
          ) : (
            <Loading />
          )}
        </div>
        <p className="foot">两个开关都关掉后，Tiro 只按你这次说的条件找人。</p>
        <div className="cap">设备权限</div>
        <div className="glist set">
          <button type="button" className="row press" onClick={askCam}>
            <span className="gi">
              <Ico n="camera" />
            </span>
            <span className="tx">
              <b>相机</b>
              <small>扫一扫时使用</small>
            </span>
            <span className="val">{CAM_LABEL[cam]}</span>
            <Ico n="chev" c="chev" />
          </button>
          <div className="row">
            <span className="gi">
              <Ico n="image" />
            </span>
            <span className="tx">
              <b>照片和文件</b>
              <small>每次发送时，在系统选择器里由你选择</small>
            </span>
          </div>
        </div>
        <p className="foot">已拒绝的权限需要在浏览器的网站设置中重新开启。</p>
      </div>
    </>
  )
}

/* ---------------- 通知 ---------------- */
const NOTIF_ROWS: [label: string, sub: string, events: string[]][] = [
  ["群消息", "开启了免打扰的群按各自的设置提醒", ["message.created"]],
  ["私聊消息", "", ["direct_message.created"]],
  [
    "协作邀请",
    "收到邀请，以及你的邀请被接受",
    ["INVITATION_SENT", "introduction.accepted"],
  ],
  [
    "评论和回复",
    "有人评论你的帖子或回复你",
    ["post.commented", "post.replied"],
  ],
  ["新的关注者", "", ["user.followed"]],
  [
    "Tiros 提醒",
    "「Tiro 眼中的你」有新的待确认描述",
    ["profile.insights.generated"],
  ],
]

export function NotifScreen() {
  const qc = useQueryClient()
  const prefs = useQuery({
    queryKey: pk.notif,
    queryFn: async () =>
      (await NotificationsService.listPreferences({ throwOnError: true })).data,
  })
  const enabled = (ev: string) =>
    prefs.data?.find((x) => x.event_type === ev)?.enabled ?? true
  const set = async (events: string[], on: boolean) => {
    const before = prefs.data
    qc.setQueryData(pk.notif, [
      ...(before ?? []).filter((x) => !events.includes(x.event_type)),
      ...events.map((event_type) => ({ event_type, enabled: on, user_id: "" })),
    ])
    try {
      for (const ev of events)
        await NotificationsService.setPreference({
          path: { event_type: ev },
          body: { enabled: on },
          throwOnError: true,
        })
    } catch (e) {
      toast(errText(e))
    }
    void qc.invalidateQueries({ queryKey: pk.notif })
  }
  return (
    <>
      <NavBar t="通知" />
      <div className="scroll set-scroll">
        {prefs.isPending ? (
          <Loading />
        ) : prefs.isError ? (
          <ErrorBlank error={prefs.error} retry={() => void prefs.refetch()} />
        ) : (
          <>
            <div className="glist set">
              {NOTIF_ROWS.map(([label, sub, events]) => (
                <TRow
                  key={label}
                  t={label}
                  sub={sub || undefined}
                  on={events.every(enabled)}
                  onChange={(on) => void set(events, on)}
                />
              ))}
            </div>
            <p className="foot">
              这些开关决定哪些事会出现在 Tiros
              的通知里。单个群的免打扰在群聊信息里设置。本版本没有系统推送，Tiros
              没打开时不会收到通知。
            </p>
          </>
        )}
      </div>
    </>
  )
}
