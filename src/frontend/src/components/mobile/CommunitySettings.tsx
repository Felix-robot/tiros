import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ChevronRight, QrCode } from "lucide-react"
import { useEffect, useState } from "react"
import { CommunitiesService, type CommunityMemberSettingUpdate, type CommunityUpdate } from "@/client"
import { Top } from "./Controls"
import type { Nav } from "./Social"
import { FEATURES } from "./features"

export function CommunitySettingsPage({ owner, id, back, go }: { owner: string; id: string; back: () => void; go: Nav }) {
  const cache = useQueryClient()
  const [problem, setProblem] = useState("")
  const [saved, setSaved] = useState("")
  const [mine, setMine] = useState<CommunityMemberSettingUpdate>({})
  const [group, setGroup] = useState<CommunityUpdate>({})
  const community = useQuery({
    queryKey: ["community", owner, id],
    queryFn: async () => (await CommunitiesService.getCommunity({ path: { community_id: id } })).data,
  })
  const setting = useQuery({
    queryKey: ["community-setting", owner, id],
    queryFn: async () => (await CommunitiesService.getMyCommunitySetting({ path: { community_id: id } })).data,
  })
  useEffect(() => {
    if (setting.data) setMine({ alias: setting.data.alias, nickname: setting.data.nickname,
      pinned: setting.data.pinned, mute_mode: setting.data.mute_mode, hidden: setting.data.hidden })
  }, [setting.data])
  useEffect(() => {
    if (community.data) setGroup({ name: community.data.name, description: community.data.description,
      kind: community.data.kind, join_policy: community.data.join_policy as CommunityUpdate["join_policy"],
      invite_policy: community.data.invite_policy,
      history_visible_to_new_members: community.data.history_visible_to_new_members,
      allow_tiros: community.data.allow_tiros })
  }, [community.data])
  const saveMine = useMutation({
    mutationFn: async () => CommunitiesService.patchMyCommunitySetting({
      path: { community_id: id }, headers: { "If-Match": String(setting.data!.version) }, body: mine,
    }),
    onSuccess: async () => {
      setSaved("个人群设置已保存。"); setProblem("")
      await cache.invalidateQueries({ queryKey: ["community-setting", owner, id] })
      await cache.invalidateQueries({ queryKey: ["communities", owner] })
      await cache.invalidateQueries({ queryKey: ["community", owner, id] })
    },
    onError: () => setProblem("保存个人设置失败，请刷新后重试。"),
  })
  const saveGroup = useMutation({
    mutationFn: async () => CommunitiesService.patchCommunity({
      path: { community_id: id }, headers: { "If-Match": String(community.data!.version) }, body: group,
    }),
    onSuccess: async () => {
      setSaved("群设置已保存。"); setProblem("")
      await cache.invalidateQueries({ queryKey: ["community", owner, id] })
      await cache.invalidateQueries({ queryKey: ["communities", owner] })
    },
    onError: () => setProblem("保存群设置失败。只有管理员可修改；请刷新后重试。"),
  })
  return <>
    <Top title={community.data?.my_alias || community.data?.name || "群设置"} back={back} />
    <section className="ti-scroll community-form community-settings">
      {community.isError || setting.isError ? <p role="status">群设置读取失败。<button onClick={() => { void community.refetch(); void setting.refetch() }}>重试</button></p> : null}
      {community.data && <button type="button" className="setting-row" onClick={() => go("community-invite", id)}>
        <QrCode /><span>邀请</span><ChevronRight /></button>}
      {setting.data && <form onSubmit={(event) => { event.preventDefault(); void saveMine.mutateAsync() }}>
        <h2>我的群设置</h2>
        <label>群备注（仅自己可见）<input maxLength={30} value={mine.alias ?? ""}
          onChange={(event) => setMine((value) => ({ ...value, alias: event.target.value }))} /></label>
        <label>我在本群的昵称<input maxLength={20} value={mine.nickname ?? ""}
          onChange={(event) => setMine((value) => ({ ...value, nickname: event.target.value }))} /></label>
        <label><input type="checkbox" checked={mine.pinned ?? false}
          onChange={(event) => setMine((value) => ({ ...value, pinned: event.target.checked }))} /> 置顶群聊</label>
        <label>消息提醒<select value={mine.mute_mode ?? "NONE"}
          onChange={(event) => setMine((value) => ({ ...value, mute_mode: event.target.value as CommunityMemberSettingUpdate["mute_mode"] }))}>
          <option value="NONE">正常提醒</option><option value="IMPORTANT">仅重要消息</option><option value="SILENT">不提醒</option>
        </select></label>
        <label><input type="checkbox" checked={mine.hidden ?? false}
          onChange={(event) => setMine((value) => ({ ...value, hidden: event.target.checked }))} /> 从我的群列表隐藏</label>
        <button className="primary" disabled={saveMine.isPending}>保存个人设置</button>
      </form>}
      {(community.data?.my_role === "OWNER" || community.data?.my_role === "MODERATOR") &&
        <form onSubmit={(event) => { event.preventDefault(); void saveGroup.mutateAsync() }}>
        <h2>管理员设置</h2>
        <label>群名称<input required maxLength={255} value={group.name ?? ""}
          onChange={(event) => setGroup((value) => ({ ...value, name: event.target.value }))} /></label>
        <label>群简介<textarea maxLength={5000} value={group.description ?? ""}
          onChange={(event) => setGroup((value) => ({ ...value, description: event.target.value }))} /></label>
        {FEATURES.groupKinds && <label>类型<select value={group.kind ?? "GROUP"}
          onChange={(event) => setGroup((value) => ({ ...value, kind: event.target.value as CommunityUpdate["kind"] }))}>
          <option value="GROUP">群聊</option><option value="COMMUNITY">社区</option><option value="PROJECT">项目组</option>
        </select></label>}
        {FEATURES.joinApproval && <label>入群方式<select value={group.join_policy ?? "INVITE_ONLY"}
          onChange={(event) => setGroup((value) => ({ ...value, join_policy: event.target.value as CommunityUpdate["join_policy"] }))}>
          <option value="INVITE_ONLY">凭邀请直接加入</option><option value="REQUEST_APPROVAL">凭邀请申请，管理员审核</option>
        </select></label>}
        {FEATURES.invitePolicy && <label>谁可以邀请成员<select value={group.invite_policy ?? "ADMINS"}
          onChange={(event) => setGroup((value) => ({ ...value, invite_policy: event.target.value as CommunityUpdate["invite_policy"] }))}>
          <option value="ADMINS">仅管理员</option><option value="ALL">所有成员</option>
        </select></label>}
        <label><input type="checkbox" checked={group.history_visible_to_new_members ?? true}
          onChange={(event) => setGroup((value) => ({ ...value, history_visible_to_new_members: event.target.checked }))} /> 新成员可查看入群前的消息</label>
        <label><input type="checkbox" checked={group.allow_tiros ?? true}
          onChange={(event) => setGroup((value) => ({ ...value, allow_tiros: event.target.checked }))} /> 允许 @Tiros 在群内按公开标签找人</label>
        <button className="primary" disabled={saveGroup.isPending}>保存群设置</button>
      </form>}
      {saved && <p role="status">{saved}</p>}
      {problem && <p role="status">{problem}</p>}
    </section>
  </>
}
