import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import { AgentService, type AgentPreferencePublic } from "@/client"

export function AgentDataPermissions({ owner }: { owner: string }) {
  const cache = useQueryClient()
  const [problem, setProblem] = useState("")
  const key = ["tiro-agent-preference", owner]
  const preference = useQuery({
    queryKey: key,
    queryFn: async () => (await AgentService.getMyAgentPreference()).data,
  })
  const save = useMutation({
    mutationFn: async (patch: Pick<AgentPreferencePublic, "use_memory" | "use_public_tags">) => {
      if (!preference.data) throw Error("Agent preference unavailable")
      return (await AgentService.updateMyAgentPreference({
        headers: { "If-Match": String(preference.data.version) },
        body: { communication_style: preference.data.communication_style, ...patch },
      })).data
    },
    onSuccess: (value) => { cache.setQueryData(key, value); setProblem("") },
    onError: async () => {
      setProblem("Agent 数据权限保存失败，已重新读取最新设置。")
      await preference.refetch()
    },
  })
  const change = (patch: Partial<Pick<AgentPreferencePublic, "use_memory" | "use_public_tags">>) => {
    if (preference.data) save.mutate({
      use_memory: preference.data.use_memory,
      use_public_tags: preference.data.use_public_tags,
      ...patch,
    })
  }
  return <section className="agent-data-permissions">
    <h2>Agent 可使用的数据</h2>
    {preference.isLoading && <p>正在读取 Agent 数据权限…</p>}
    {preference.isError && <p role="status">读取失败。<button onClick={() => void preference.refetch()}>重试</button></p>}
    {preference.data && <>
      <label className="setting-row"><span>已确认的私人记忆</span>
        <input type="checkbox" role="switch" checked={preference.data.use_memory}
          disabled={save.isPending} onChange={(event) => change({ use_memory: event.target.checked })} />
      </label>
      <label className="setting-row"><span>已确认的公开主页标签</span>
        <input type="checkbox" role="switch" checked={preference.data.use_public_tags}
          disabled={save.isPending} onChange={(event) => change({ use_public_tags: event.target.checked })} />
      </label>
    </>}
    <p>关闭后，运行中的 Agent 后续模型调用也不再读取对应数据。私人记忆不会因此被公开。</p>
    <div className="setting-row"><span>群聊内容<small>你的 Tiro 当前不读取群消息；授权功能尚未开放。</small></span></div>
    {problem && <p role="status">{problem}</p>}
  </section>
}
