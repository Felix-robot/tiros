import {
  useMutation,
  useQueries,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import {
  Brain,
  Check,
  ChevronRight,
  CircleCheck,
  Fingerprint,
  ListChecks,
  Orbit,
  Pencil,
} from "lucide-react"
import { useEffect, useRef, useState } from "react"
import {
  AgentService,
  MarketplaceService,
  type AgentMessagePublic,
} from "@/client"
import { Cat, Top } from "./Controls"
import { formatMemoryMarkdown, memoryText, parseMemoryMarkdown } from "./memoryMarkdown"
import type { Pocket } from "./model"
import { PublicProfileEditor } from "./PublicProfileEditor"

const labels = ["记忆与人设", "虚拟形象", "任务"]
const icons = [Fingerprint, Orbit, ListChecks]
const statuses: Record<string, string> = {
  COMPLETED: "已完成",
  AWAITING_APPROVAL: "等待审批",
  RECEIVED: "已收到",
  FAILED_FINAL: "执行失败",
  FAILED_RETRYABLE: "待重试",
  CANCELLED: "已取消",
}

export function Profile({
  pocket,
  update,
  back,
  owner,
  messages,
  contact,
}: {
  pocket: Pocket
  update: (v: Partial<Pocket>) => void
  back: () => void
  owner: string
  messages: AgentMessagePublic[]
  contact?: string
}) {
  const [tab, setTab] = useState(0)
  const [detail, setDetail] = useState("")
  const [draft, setDraft] = useState(pocket.persona)
  const [headline, setHeadline] = useState("")
  const [bio, setBio] = useState("")
  const [skills, setSkills] = useState("")
  const [location, setLocation] = useState("")
  const [memoryDraft, setMemoryDraft] = useState("")
  const [editingMemory, setEditingMemory] = useState<string | null>(null)
  const [memoryProblem, setMemoryProblem] = useState("")
  const [memoryNotice, setMemoryNotice] = useState("")
  const [importingMemories, setImportingMemories] = useState(false)
  const preferenceOwner = useRef<string | null>(null)
  const preferenceDirty = useRef(false)
  const cache = useQueryClient()
  const profile = useQuery({
    queryKey: ["tiro-profile", owner],
    queryFn: async () => (await MarketplaceService.getProfile()).data,
    enabled: !contact,
  })
  const preference = useQuery({
    queryKey: ["tiro-agent-preference", owner],
    queryFn: async () => (await AgentService.getMyAgentPreference()).data,
    enabled: !contact && detail === "人设",
  })
  useEffect(() => {
    if (preference.data && preferenceOwner.current !== owner) {
      if (!preferenceDirty.current)
        setDraft(preference.data.communication_style || pocket.persona)
      preferenceOwner.current = owner
    }
  }, [preference.data, pocket.persona, owner])
  useEffect(() => {
    if (!profile.data) return
    setHeadline(profile.data.headline ?? "")
    setBio(profile.data.bio ?? "")
    setSkills((profile.data.skills ?? []).join("，"))
    setLocation(profile.data.location ?? "")
  }, [profile.data])
  const saveProfile = useMutation({
    mutationFn: () =>
      MarketplaceService.updateProfile({
        headers: profile.data
          ? { "If-Match": String(profile.data.version) }
          : undefined,
        body: {
          headline: headline.trim() || null,
          bio: bio.trim() || null,
          skills: skills
            .split(/[,，]+/u)
            .map((item) => item.trim())
            .filter(Boolean),
          location: location.trim() || null,
        },
      }),
    onSuccess: async () => {
      await cache.invalidateQueries({ queryKey: ["tiro-profile", owner] })
    },
  })
  const savePreference = useMutation({
    mutationFn: () => AgentService.updateMyAgentPreference({
      headers: { "If-Match": String(preference.data?.version ?? 0) },
      body: { communication_style: draft.trim() },
    }),
    onSuccess: async (result) => {
      preferenceDirty.current = false
      update({ persona: result.data.communication_style })
      await cache.invalidateQueries({ queryKey: ["tiro-agent-preference", owner] })
    },
  })
  const memories = useQuery({
    queryKey: ["tiro-memory", owner],
    queryFn: async () => (await AgentService.listMemories()).data,
    enabled: !contact && detail === "记忆",
  })
  const proposals = useQuery({
    queryKey: ["tiro-memory-proposals", owner],
    queryFn: async () =>
      (
        await AgentService.listMemoryProposals({
          query: { status_filter: "PENDING" },
        })
      ).data,
    enabled: !contact && detail === "记忆",
  })
  const decideProposal = useMutation({
    mutationFn: ({ id, accept }: { id: string; accept: boolean }) =>
      accept
        ? AgentService.approveMemoryProposal({ path: { proposal_id: id } })
        : AgentService.rejectMemoryProposal({ path: { proposal_id: id } }),
    onSuccess: async () => {
      await Promise.all([
        cache.invalidateQueries({ queryKey: ["tiro-memory", owner] }),
        cache.invalidateQueries({
          queryKey: ["tiro-memory-proposals", owner],
        }),
      ])
    },
    onError: () => setMemoryProblem("记忆确认失败，请刷新后重试。"),
  })
  const createMemory = useMutation({
    mutationFn: (text: string) => AgentService.createMemoryProposal({
      body: { memory_type: "SEMANTIC", content: { text }, source_type: "USER" },
    }),
    onSuccess: async () => {
      setMemoryDraft("")
      setMemoryNotice("已加入待确认列表；确认后才会被 Tiros 使用。")
      await cache.invalidateQueries({ queryKey: ["tiro-memory-proposals", owner] })
    },
    onError: () => setMemoryProblem("新增记忆建议失败，请重试。"),
  })
  const correctMemory = useMutation({
    mutationFn: ({ id, text }: { id: string; text: string }) =>
      AgentService.correctMemory({ path: { memory_id: id }, body: { content: { text } } }),
    onSuccess: async () => {
      setEditingMemory(null)
      setMemoryDraft("")
      setMemoryNotice("修正建议已提交，确认后会替换原记忆。")
      await cache.invalidateQueries({ queryKey: ["tiro-memory-proposals", owner] })
    },
    onError: () => setMemoryProblem("修正记忆失败，请重试。"),
  })
  const revokeMemory = useMutation({
    mutationFn: (id: string) => AgentService.revokeMemory({ path: { memory_id: id } }),
    onSuccess: async () => {
      setMemoryNotice("这条记忆已撤回。")
      await cache.invalidateQueries({ queryKey: ["tiro-memory", owner] })
    },
    onError: () => setMemoryProblem("撤回记忆失败，请重试。"),
  })
  async function importMemoryMarkdown(file: File) {
    setMemoryProblem("")
    setMemoryNotice("")
    if (file.size > 200 * 1024) {
      setMemoryProblem("Markdown 文件不能超过 200 KB。")
      return
    }
    let source: string
    try {
      source = await file.text()
    } catch {
      setMemoryProblem("读取 Markdown 文件失败，请重试。")
      return
    }
    let lines: string[]
    try {
      lines = parseMemoryMarkdown(source)
    } catch (error) {
      setMemoryProblem(error instanceof Error ? error.message : "Markdown 格式错误。")
      return
    }
    const known = new Set([
      ...(memories.data ?? []).map((item) => memoryText(item.content)),
      ...(proposals.data ?? []).map((item) => memoryText(item.content)),
    ])
    const pending = lines.filter((line) => !known.has(line))
    setImportingMemories(true)
    let created = 0
    try {
      for (const text of pending) {
        await AgentService.createMemoryProposal({
          body: { memory_type: "SEMANTIC", content: { text }, source_type: "USER_IMPORT" },
        })
        created += 1
      }
      setMemoryNotice(`已导入 ${created} 条待确认建议；没有覆盖原记忆。`)
    } catch {
      setMemoryProblem(`已导入 ${created} 条，后续导入失败；请检查待确认列表后重试。`)
    } finally {
      setImportingMemories(false)
      await cache.invalidateQueries({ queryKey: ["tiro-memory-proposals", owner] })
    }
  }
  function exportMemoryMarkdown() {
    const text = formatMemoryMarkdown((memories.data ?? []).map((item) => item.content))
    const url = URL.createObjectURL(new Blob([text], { type: "text/markdown;charset=utf-8" }))
    const link = document.createElement("a")
    link.href = url
    link.download = "tiros-memory.md"
    document.body.append(link)
    link.click()
    link.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  const tasks = messages
    .filter((m) => m.role === "user" && m.run_id)
    .slice(-15)
    .reverse()
  const runs = useQueries({
    queries: tasks.map((m) => ({
      queryKey: ["tiro-tasks", owner, m.run_id],
      queryFn: async () =>
        (await AgentService.getAgentRun({ path: { run_id: m.run_id! } })).data,
      enabled: tab === 2 && !contact,
    })),
  })
  return (
    <>
      <Top
        title={contact ? "联系人 PA" : "我的 PA"}
        back={detail ? () => setDetail("") : back}
      />
      <section className="ti-scroll profile">
        <div className="profile-portrait">
          <Cat large tone={contact ? 1 : pocket.tone} />
        </div>
        <h1 className="wordmark">{contact ? contact + "的 PA" : "Tiros"}</h1>
        {contact ? (
          <p className="empty-note">对方尚未分享 PA 资料</p>
        ) : (
          <>
            <div
              role="tablist"
              className="profile-tabs"
              style={{ "--index": tab } as React.CSSProperties}
            >
              {labels.map((s, i) => {
                const Icon = icons[i]
                return (
                  <button
                    role="tab"
                    aria-selected={tab === i}
                    onClick={() => {
                      setTab(i)
                      setDetail("")
                    }}
                    aria-label={s}
                    title={s}
                    key={s}
                  >
                    <Icon size={17} />
                  </button>
                )
              })}
            </div>
            <div className="profile-body" key={tab + detail}>
              {tab === 0 && !detail && (
                <div className="memory-cards">
                  <button onClick={() => setDetail("人设")}>
                    <Fingerprint />
                    <b>人设</b>
                    <ChevronRight />
                  </button>
                  <button onClick={() => setDetail("记忆")}>
                    <Brain />
                    <b>记忆</b>
                    <ChevronRight />
                  </button>
                  <button onClick={() => setDetail("公开主页")}>
                    <Fingerprint />
                    <b>公开主页</b>
                    <ChevronRight />
                  </button>
                </div>
              )}
              {detail === "人设" && (<>
                <form
                  onSubmit={(e) => {
                    e.preventDefault()
                    saveProfile.mutate()
                  }}
                >
                  <label className="field-label">
                    对外标题
                    <input
                      value={headline}
                      onChange={(e) => setHeadline(e.target.value)}
                      placeholder="例如：独立产品设计师"
                      maxLength={255}
                    />
                  </label>
                  <label className="field-label">
                    个人简介
                    <textarea
                      value={bio}
                      onChange={(e) => setBio(e.target.value)}
                      placeholder="介绍你的经历、偏好和合作方式"
                      maxLength={5000}
                    />
                  </label>
                  <label className="field-label">
                    技能标签
                    <input
                      value={skills}
                      onChange={(e) => setSkills(e.target.value)}
                      placeholder="产品、React、摄影"
                    />
                  </label>
                  <label className="field-label">
                    所在地
                    <input
                      value={location}
                      onChange={(e) => setLocation(e.target.value)}
                      maxLength={255}
                    />
                  </label>
                  <button className="primary" disabled={saveProfile.isPending}>
                    <Pencil size={16} />
                    保存公开资料
                  </button>
                  {saveProfile.isError && (
                    <p className="problem">资料已变化，请刷新后重试。</p>
                  )}
                </form>
                <form onSubmit={(event) => { event.preventDefault(); savePreference.mutate() }}>
                  <label className="field-label">
                    与 Tiros 相处方式 · 跨设备同步
                    <textarea value={draft} onChange={(event) => { preferenceDirty.current = true; setDraft(event.target.value) }}
                      placeholder="写下你偏好的回复语气和表达方式" maxLength={600} />
                  </label>
                  <p className="empty-note">沟通偏好只影响回复方式，不改变工具权限或审批规则。</p>
                  <button className="primary" disabled={preference.isLoading || savePreference.isPending}>
                    保存沟通偏好
                  </button>
                  {preference.isError && <p className="problem">沟通偏好加载失败，请重试。</p>}
                  {savePreference.isError && <p className="problem">沟通偏好已变化，请刷新后重试。</p>}
                  {savePreference.isSuccess && <p>沟通偏好已保存。</p>}
                </form>
              </>)}
              {detail === "记忆" && (
                <>
                  <p className="empty-note">记忆仅你可见。新增和修正会先进入待确认列表，确认后才供 Tiros 使用。</p>
                  <form onSubmit={(event) => {
                    event.preventDefault()
                    const text = memoryDraft.trim()
                    if (!text) return
                    setMemoryProblem("")
                    setMemoryNotice("")
                    if (editingMemory) correctMemory.mutate({ id: editingMemory, text })
                    else createMemory.mutate(text)
                  }}>
                    <label className="field-label">
                      {editingMemory ? "修正记忆" : "新增记忆"}
                      <textarea value={memoryDraft} onChange={(event) => setMemoryDraft(event.target.value)}
                        placeholder="例如：我周三下午有课" maxLength={500} />
                    </label>
                    <div className="memory-actions">
                      <button className="primary" disabled={!memoryDraft.trim() || createMemory.isPending || correctMemory.isPending}>
                        {editingMemory ? "提交修正建议" : "提交记忆建议"}
                      </button>
                      {editingMemory && <button type="button" onClick={() => { setEditingMemory(null); setMemoryDraft("") }}>取消修正</button>}
                    </div>
                  </form>
                  <div className="memory-actions">
                    <label className="memory-import">导入 Markdown 为待确认建议
                      <input type="file" accept=".md,.markdown,text/markdown,text/plain" disabled={importingMemories}
                        onChange={(event) => { const file = event.target.files?.[0]; event.target.value = ""; if (file) void importMemoryMarkdown(file) }} />
                    </label>
                    <button disabled={!memories.data?.length} onClick={exportMemoryMarkdown}>导出已确认记忆 .md</button>
                  </div>
                  {memoryProblem && <p role="status" className="problem">{memoryProblem}</p>}
                  {memoryNotice && <p role="status">{memoryNotice}</p>}
                  {!!proposals.data?.length && (
                    <div className="memory-proposals">
                      <h2>等待你确认</h2>
                      {proposals.data.map((proposal) => (
                        <article key={proposal.id}>
                          <p>{memoryText(proposal.content)}</p>
                          <div>
                            <button
                              disabled={decideProposal.isPending}
                              onClick={() =>
                                decideProposal.mutate({
                                  id: proposal.id,
                                  accept: false,
                                })
                              }
                            >
                              忽略
                            </button>
                            <button
                              disabled={decideProposal.isPending}
                              onClick={() =>
                                decideProposal.mutate({
                                  id: proposal.id,
                                  accept: true,
                                })
                              }
                            >
                              加入记忆
                            </button>
                          </div>
                        </article>
                      ))}
                    </div>
                  )}
                  <h2>已确认的记忆</h2>
                  {memories.isPending ? (
                    <p>正在读取…</p>
                  ) : memories.isError ? (
                    <button
                      className="plain"
                      onClick={() => memories.refetch()}
                    >
                      读取失败，重试
                    </button>
                  ) : memories.data?.length ? (
                    memories.data.map((m) => (
                      <article className="memory-entry" key={m.id}>
                        <p>{memoryText(m.content) || m.memory_type}</p>
                        <div className="memory-actions">
                          <button onClick={() => { setEditingMemory(m.id); setMemoryDraft(memoryText(m.content)); setMemoryProblem(""); setMemoryNotice("") }}>修正</button>
                          <button disabled={revokeMemory.isPending} onClick={() => {
                            if (window.confirm("撤回这条记忆？撤回后 Tiros 不再使用它。")) revokeMemory.mutate(m.id)
                          }}>撤回</button>
                        </div>
                      </article>
                    ))
                  ) : (
                    <p className="empty-note">还没有已确认的记忆</p>
                  )}
                </>
              )}
              {detail === "公开主页" && <PublicProfileEditor owner={owner} />}
              {tab === 1 && (
                <>
                  <h2>虚拟形象</h2>
                  <div className="tones">
                    {["原色", "暖光", "冷光"].map((n, i) => (
                      <button
                        key={n}
                        aria-label={n}
                        aria-pressed={pocket.tone === i}
                        onClick={() => update({ tone: i })}
                      >
                        <Cat tone={i} />
                        <span>{n}</span>
                        {pocket.tone === i && <Check size={14} />}
                      </button>
                    ))}
                  </div>
                </>
              )}
              {tab === 2 && (
                <>
                  <h2>任务</h2>
                  {!tasks.length ? (
                    <p className="empty-note">
                      与 Tiros 对话后，可以在这里查看任务。
                    </p>
                  ) : (
                    tasks.map((m, i) => (
                      <div className="list-line" key={m.id}>
                        <CircleCheck size={18} />
                        <span>{m.content}</span>
                        <small>
                          {runs[i].isError
                            ? "读取失败"
                            : (statuses[runs[i].data?.status ?? ""] ??
                              "读取中")}
                        </small>
                      </div>
                    ))
                  )}
                </>
              )}
            </div>
          </>
        )}
      </section>
    </>
  )
}
