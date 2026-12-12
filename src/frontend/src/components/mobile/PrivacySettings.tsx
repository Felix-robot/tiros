import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import { PrivacyService, type PrivacySettingsUpdate } from "@/client"

export function PrivacySettings({ owner }: { owner: string }) {
  const cache = useQueryClient()
  const [problem, setProblem] = useState("")
  const key = ["privacy-settings", owner]
  const privacy = useQuery({
    queryKey: key,
    queryFn: async () => (await PrivacyService.getMyPrivacy()).data,
  })
  const save = useMutation({
    mutationFn: async (body: PrivacySettingsUpdate) => {
      if (!privacy.data) throw Error("Privacy settings unavailable")
      return (await PrivacyService.putMyPrivacy({
        headers: { "If-Match": String(privacy.data.version) }, body,
      })).data
    },
    onSuccess: (value) => { cache.setQueryData(key, value); setProblem("") },
    onError: async () => {
      setProblem("隐私设置保存失败，已重新读取最新状态。")
      await privacy.refetch()
    },
  })
  const change = (patch: Partial<PrivacySettingsUpdate>) => {
    if (privacy.data) save.mutate({
      tiros_recommendable: privacy.data.tiros_recommendable,
      invitation_scope: privacy.data.invitation_scope,
      ...patch,
    })
  }
  return <div className="privacy-settings">
    <h2>找人与邀请隐私</h2>
    {privacy.isLoading && <p>正在读取隐私设置…</p>}
    {privacy.isError && <p role="status">读取失败。<button onClick={() => void privacy.refetch()}>重试</button></p>}
    {privacy.data && <>
      <label className="setting-row">
        <span>出现在 Tiros 推荐中</span>
        <input type="checkbox" role="switch" checked={privacy.data.tiros_recommendable}
          disabled={save.isPending} onChange={(event) => change({ tiros_recommendable: event.target.checked })} />
      </label>
      <label className="setting-row">
        <span>谁能邀请我协作</span>
        <select value={privacy.data.invitation_scope} disabled={save.isPending}
          onChange={(event) => change({ invitation_scope: event.target.value as PrivacySettingsUpdate["invitation_scope"] })}>
          <option value="ANYONE">所有人</option>
          <option value="SHARED_COMMUNITIES">共同群成员</option>
          <option value="NONE">暂不接收</option>
        </select>
      </label>
      <p>“同校”需要身份核验，当前自填学校或机构不作为邀请权限依据。已建立的联系不受新邀请设置影响。</p>
    </>}
    {problem && <p role="status">{problem}</p>}
  </div>
}
