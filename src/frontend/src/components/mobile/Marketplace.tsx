import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  CheckCircle2,
  Handshake,
  Inbox,
  Pause,
  Pencil,
  Play,
  Plus,
  Radar,
  RefreshCw,
  Send,
  Store,
  Users,
  X,
} from "lucide-react"
import { useState, type ReactNode } from "react"
import {
  MarketplaceService,
  type MatchCandidatePublic,
  type MatchRunPublic,
  type OfferPublic,
  type RequestPublic,
} from "@/client"
import { newMobileId } from "./model"
import { IconButton } from "./Controls"
import { PaShare } from "./PaShare"

type MarketTab = "requests" | "offers" | "connections" | "circles"

const requestStatus: Record<string, string> = {
  DRAFT: "草稿",
  OPEN: "匹配中",
  PAUSED: "已暂停",
  FULFILLED: "已完成",
  CANCELLED: "已取消",
  EXPIRED: "已过期",
}
const offerStatus: Record<string, string> = {
  DRAFT: "草稿",
  ACTIVE: "可匹配",
  PAUSED: "已暂停",
  CLOSED: "已关闭",
}
const connectionStatus: Record<string, string> = {
  PENDING: "待回应",
  ACCEPTED: "已连接",
  DECLINED: "已婉拒",
  CANCELLED: "已取消",
}

function tags(value: string) {
  return value
    .split(/[,，\s]+/u)
    .map((item) => item.trim())
    .filter(Boolean)
}

export function Marketplace({
  owner,
  openDrawer,
  createWithAgent,
}: {
  owner: string
  openDrawer: () => void
  createWithAgent: () => void
}) {
  const cache = useQueryClient()
  const [tab, setTab] = useState<MarketTab>("requests")
  const [offerForm, setOfferForm] = useState(false)
  const [circleForm, setCircleForm] = useState(false)
  const [editing, setEditing] = useState<RequestPublic | null>(null)
  const [matchRun, setMatchRun] = useState<MatchRunPublic | null>(null)
  const [problem, setProblem] = useState("")

  const requests = useQuery({
    queryKey: ["market-requests", owner],
    queryFn: async () =>
      (
        await MarketplaceService.listRequests({ query: { limit: 100 } })
      ).data,
  })
  const offers = useQuery({
    queryKey: ["market-offers", owner],
    queryFn: async () =>
      (await MarketplaceService.listOffers({ query: { limit: 100 } })).data,
  })
  const connections = useQuery({
    queryKey: ["market-connections", owner],
    queryFn: async () =>
      (
        await MarketplaceService.listConnections({ query: { limit: 100 } })
      ).data,
  })
  const circles = useQuery({
    queryKey: ["market-circles", owner],
    queryFn: async () => (await MarketplaceService.listCircles()).data,
  })
  const run = useQuery({
    queryKey: ["market-match-run", owner, matchRun?.id],
    enabled: !!matchRun,
    queryFn: async () =>
      (
        await MarketplaceService.getMatchRun({
          path: { run_id: matchRun!.id },
        })
      ).data,
    refetchInterval: (query) =>
      query.state.data && query.state.data.status !== "COMPLETED" ? 900 : false,
  })
  const results = useQuery({
    queryKey: ["market-match-results", owner, matchRun?.id],
    enabled: run.data?.status === "COMPLETED",
    queryFn: async () =>
      (
        await MarketplaceService.listMatchResults({
          path: { run_id: matchRun!.id },
          query: { limit: 50 },
        })
      ).data,
  })

  async function refresh(...keys: string[]) {
    await Promise.all(
      keys.map((key) => cache.invalidateQueries({ queryKey: [key, owner] })),
    )
  }
  const requestAction = useMutation({
    mutationFn: async ({ action, item }: { action: string; item: RequestPublic }) => {
      const path = { request_id: item.id }
      if (action === "activate") return MarketplaceService.activateRequest({ path })
      if (action === "pause") return MarketplaceService.pauseRequest({ path })
      if (action === "complete") return MarketplaceService.completeRequest({ path })
      return MarketplaceService.cancelRequest({ path })
    },
    onSuccess: () => refresh("market-requests"),
    onError: () => setProblem("需求状态没有更新，请刷新后重试。"),
  })
  const offerAction = useMutation({
    mutationFn: async ({ active, item }: { active: boolean; item: OfferPublic }) =>
      active
        ? MarketplaceService.activateOffer({ path: { offer_id: item.id } })
        : MarketplaceService.pauseOffer({ path: { offer_id: item.id } }),
    onSuccess: () => refresh("market-offers"),
    onError: () => setProblem("供给状态没有更新，请稍后重试。"),
  })
  const matching = useMutation({
    mutationFn: async (item: RequestPublic) =>
      (
        await MarketplaceService.postMatchRun({
          path: { request_id: item.id },
          headers: { "Idempotency-Key": newMobileId() },
        })
      ).data,
    onSuccess: (data) => setMatchRun(data),
    onError: () => setProblem("暂时无法开始匹配，请确认需求已经发布。"),
  })
  const invitation = useMutation({
    mutationFn: async (candidate: MatchCandidatePublic) =>
      MarketplaceService.postConnection({
        headers: { "Idempotency-Key": newMobileId() },
        body: {
          request_id: matchRun!.request_id,
          match_run_id: matchRun!.id,
          candidate_id: candidate.candidate_id,
          initial_message: `你好，我对你提供的“${candidate.title}”很感兴趣，想进一步交流。`,
        },
      }),
    onSuccess: () => refresh("market-connections"),
    onError: () => setProblem("邀请没有发送，候选可能已不可用。"),
  })
  const connectionAction = useMutation({
    mutationFn: async ({ id, accept }: { id: string; accept: boolean }) =>
      accept
        ? MarketplaceService.acceptConnection({ path: { connection_id: id } })
        : MarketplaceService.declineConnection({ path: { connection_id: id } }),
    onSuccess: () => refresh("market-connections"),
    onError: () => setProblem("回应没有保存，请检查连接后重试。"),
  })

  const loading =
    (tab === "requests" && requests.isPending) ||
    (tab === "offers" && offers.isPending) ||
    (tab === "connections" && connections.isPending) ||
    (tab === "circles" && circles.isPending)
  const failed =
    (tab === "requests" && requests.isError) ||
    (tab === "offers" && offers.isError) ||
    (tab === "connections" && connections.isError) ||
    (tab === "circles" && circles.isError)

  return (
    <>
      <header className="ti-top market-head">
        <IconButton label="打开侧栏" onClick={openDrawer}>
          <span className="menu-lines" />
        </IconButton>
        <strong>供需</strong>
        <IconButton
          label="刷新供需数据"
          onClick={() => void refresh("market-requests", "market-offers", "market-connections", "market-circles")}
        >
          <RefreshCw size={18} />
        </IconButton>
      </header>
      <section className="ti-scroll market-page">
        <div className="market-hero">
          <div>
            <small>由 Tiros 理解，平台确定性执行</small>
            <h1>让合适的人与需求相遇</h1>
          </div>
          <button className="primary" onClick={createWithAgent}>
            <Plus size={17} /> 创建需求
          </button>
        </div>
        <div className="market-tabs" role="tablist">
          {(
            [
              ["requests", "需求", Radar],
              ["offers", "供给", Store],
              ["connections", "连接", Inbox],
              ["circles", "圈子", Users],
            ] as const
          ).map(([id, label, Icon]) => (
            <button
              key={id}
              role="tab"
              aria-selected={tab === id}
              onClick={() => setTab(id)}
            >
              <Icon size={17} /> {label}
            </button>
          ))}
        </div>
        {problem && (
          <p className="problem" role="status">
            {problem} <button onClick={() => setProblem("")}>关闭</button>
          </p>
        )}
        {loading && <p className="market-empty">正在读取…</p>}
        {failed && <p className="market-empty">读取失败，请刷新重试。</p>}

        {tab === "requests" && !loading && (
          <div className="market-list">
            {!requests.data?.length && (
              <Empty icon={<Radar />} text="还没有需求，先让 Tiros 帮你整理。" />
            )}
            {requests.data?.map((item) => (
              <article className="market-card" key={item.id}>
                <CardHead
                  title={item.goal}
                  status={requestStatus[item.status] ?? item.status}
                  meta={`v${item.version} · ${item.visibility_scope === "PRIVATE" ? "仅自己" : item.visibility_scope === "PUBLIC" ? "公开" : "指定圈子"}`}
                />
                <p>{item.raw_text}</p>
                {!!item.required_tags.length && (
                  <div className="tag-row">
                    {item.required_tags.map((tag) => <span key={tag}>{tag}</span>)}
                  </div>
                )}
                <div className="market-actions">
                  {item.status === "DRAFT" && (
                    <button onClick={() => requestAction.mutate({ action: "activate", item })}>
                      <Play size={15} /> 发布
                    </button>
                  )}
                  {item.status === "OPEN" && (
                    <>
                      <button onClick={() => matching.mutate(item)}>
                        <Radar size={15} /> 匹配
                      </button>
                      <button title="暂停后不再匹配，也不能发送新邀请；已有连接仍可继续交流" onClick={() => requestAction.mutate({ action: "pause", item })}>
                        <Pause size={15} /> 暂停找人
                      </button>
                      <button onClick={() => requestAction.mutate({ action: "complete", item })}>
                        <CheckCircle2 size={15} /> 完成
                      </button>
                      {item.visibility_scope === "PUBLIC" && !item.community_id && (
                        <PaShare
                          displayName={owner.includes("@") ? "Tiros 用户" : owner}
                          tone={0}
                          requestId={item.id}
                        />
                      )}
                    </>
                  )}
                  {item.status === "PAUSED" && (
                    <button onClick={() => requestAction.mutate({ action: "activate", item })}>
                      <Play size={15} /> 继续
                    </button>
                  )}
                  {["DRAFT", "OPEN", "PAUSED"].includes(item.status) && (
                    <button onClick={() => setEditing(item)}>
                      <Pencil size={15} /> 编辑
                    </button>
                  )}
                </div>
              </article>
            ))}
          </div>
        )}

        {tab === "offers" && !loading && (
          <div className="market-list">
            <button className="market-create" onClick={() => setOfferForm(!offerForm)}>
              {offerForm ? <X size={17} /> : <Plus size={17} />}
              {offerForm ? "收起" : "添加我的供给"}
            </button>
            {offerForm && (
              <OfferForm
                done={() => {
                  setOfferForm(false)
                  void refresh("market-offers")
                }}
                fail={() => setProblem("供给没有保存，请检查填写内容。")}
              />
            )}
            {!offers.data?.length && !offerForm && (
              <Empty icon={<Store />} text="写下你可以提供的能力或资源。" />
            )}
            {offers.data?.map((item) => (
              <article className="market-card" key={item.id}>
                <CardHead
                  title={item.title}
                  status={offerStatus[item.status] ?? item.status}
                  meta={`${item.remote_allowed ? "可远程" : item.location ?? "线下"} · 容量 ${item.capacity}`}
                />
                {item.description && <p>{item.description}</p>}
                <div className="tag-row">{item.tags.map((tag) => <span key={tag}>{tag}</span>)}</div>
                <div className="market-actions">
                  {item.status !== "ACTIVE" ? (
                    <button onClick={() => offerAction.mutate({ active: true, item })}>
                      <Play size={15} /> 激活
                    </button>
                  ) : (
                    <button onClick={() => offerAction.mutate({ active: false, item })}>
                      <Pause size={15} /> 暂停
                    </button>
                  )}
                </div>
              </article>
            ))}
          </div>
        )}

        {tab === "connections" && !loading && (
          <div className="market-list">
            {!connections.data?.length && (
              <Empty icon={<Handshake />} text="匹配后发送邀请，连接会出现在这里。" />
            )}
            {connections.data?.map((item) => (
              <article className="market-card" key={item.id}>
                <CardHead
                  title={item.requester_id === owner ? "我发出的邀请" : "收到的邀请"}
                  status={connectionStatus[item.status] ?? item.status}
                  meta={new Date(item.created_at).toLocaleDateString("zh-CN")}
                />
                <p>{item.initial_message}</p>
                {item.status === "PENDING" && item.recipient_id === owner && (
                  <div className="market-actions">
                    <button onClick={() => connectionAction.mutate({ id: item.id, accept: true })}>
                      接受
                    </button>
                    <button onClick={() => connectionAction.mutate({ id: item.id, accept: false })}>
                      婉拒
                    </button>
                  </div>
                )}
              </article>
            ))}
          </div>
        )}

        {tab === "circles" && !loading && (
          <div className="market-list">
            <button className="market-create" onClick={() => setCircleForm(!circleForm)}>
              {circleForm ? <X size={17} /> : <Plus size={17} />}
              {circleForm ? "收起" : "创建可见圈子"}
            </button>
            {circleForm && (
              <CircleForm
                done={() => {
                  setCircleForm(false)
                  void refresh("market-circles")
                }}
                fail={() => setProblem("圈子没有创建，请稍后重试。")}
              />
            )}
            {!circles.data?.length && !circleForm && (
              <Empty icon={<Users />} text="圈子用于控制需求与供给的可见范围。" />
            )}
            {circles.data?.map((item) => (
              <article className="market-card" key={item.id}>
                <CardHead title={item.name} status={`${item.member_count} 人`} meta="私密圈子" />
                {item.description && <p>{item.description}</p>}
              </article>
            ))}
          </div>
        )}

        {matchRun && (
          <div className="market-modal" role="dialog" aria-modal="true" aria-label="匹配结果">
            <div className="market-modal-card">
              <button className="modal-close" aria-label="关闭匹配结果" onClick={() => setMatchRun(null)}>
                <X />
              </button>
              <small>本地权限过滤后排序</small>
              <h2>匹配结果</h2>
              {run.data?.status !== "COMPLETED" ? (
                <p>正在召回与排序候选…</p>
              ) : results.isPending ? (
                <p>正在读取候选…</p>
              ) : results.data?.items.length ? (
                <div className="candidate-list">
                  {results.data.items.map((candidate) => (
                    <article key={candidate.candidate_id}>
                      <b>{candidate.rank}. {candidate.title}</b>
                      {candidate.description && <p>{candidate.description}</p>}
                      <div className="tag-row">{candidate.tags.map((tag) => <span key={tag}>{tag}</span>)}</div>
                      {candidate.reasons.map((reason) => <small key={reason.code}>{reason.text}</small>)}
                      <button
                        disabled={!candidate.can_invite || invitation.isPending}
                        onClick={() => invitation.mutate(candidate)}
                      >
                        <Send size={15} /> 邀请交流
                      </button>
                      {!candidate.can_invite && <small>当前需求或候选条件已变化，暂不可邀请。</small>}
                    </article>
                  ))}
                </div>
              ) : (
                <p>暂时没有合适候选，可以调整标签后重试。</p>
              )}
            </div>
          </div>
        )}
        {editing && (
          <RequestEditor
            item={editing}
            close={() => setEditing(null)}
            saved={() => {
              setEditing(null)
              void refresh("market-requests")
            }}
            fail={() => setProblem("需求已发生变化，请刷新后重新编辑。")}
          />
        )}
      </section>
    </>
  )
}

function CardHead({ title, status, meta }: { title: string; status: string; meta: string }) {
  return (
    <header className="market-card-head">
      <div><h2>{title}</h2><small>{meta}</small></div>
      <span>{status}</span>
    </header>
  )
}

function Empty({ icon, text }: { icon: ReactNode; text: string }) {
  return <div className="market-empty">{icon}<p>{text}</p></div>
}

function OfferForm({ done, fail }: { done: () => void; fail: () => void }) {
  const [title, setTitle] = useState("")
  const [description, setDescription] = useState("")
  const [tagText, setTagText] = useState("")
  const create = useMutation({
    mutationFn: () => MarketplaceService.postOffer({
      headers: { "Idempotency-Key": newMobileId() },
      body: {
        title: title.trim(), description: description.trim() || null,
        tags: tags(tagText), remote_allowed: true, capacity: 1,
        visibility_scope: "PRIVATE", circle_ids: [], availability: {},
      },
    }),
    onSuccess: done,
    onError: fail,
  })
  return (
    <form className="market-form" onSubmit={(event) => { event.preventDefault(); if (title.trim()) create.mutate() }}>
      <label>供给标题<input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={255} required /></label>
      <label>介绍<textarea value={description} onChange={(e) => setDescription(e.target.value)} maxLength={10000} /></label>
      <label>标签<input value={tagText} onChange={(e) => setTagText(e.target.value)} placeholder="设计、React、深圳" /></label>
      <button className="primary" disabled={create.isPending}>保存为私有草稿</button>
    </form>
  )
}

function CircleForm({ done, fail }: { done: () => void; fail: () => void }) {
  const [name, setName] = useState("")
  const [description, setDescription] = useState("")
  const create = useMutation({
    mutationFn: () => MarketplaceService.createCircle({ body: { name: name.trim(), description: description.trim() || null } }),
    onSuccess: done,
    onError: fail,
  })
  return (
    <form className="market-form" onSubmit={(event) => { event.preventDefault(); if (name.trim()) create.mutate() }}>
      <label>圈子名称<input value={name} onChange={(e) => setName(e.target.value)} required maxLength={255} /></label>
      <label>说明<textarea value={description} onChange={(e) => setDescription(e.target.value)} maxLength={5000} /></label>
      <button className="primary" disabled={create.isPending}>创建圈子</button>
    </form>
  )
}

function RequestEditor({ item, close, saved, fail }: { item: RequestPublic; close: () => void; saved: () => void; fail: () => void }) {
  const [goal, setGoal] = useState(item.goal)
  const [raw, setRaw] = useState(item.raw_text)
  const [tagText, setTagText] = useState(item.required_tags.join("，"))
  const [visibility, setVisibility] = useState(item.visibility_scope)
  const save = useMutation({
    mutationFn: () => MarketplaceService.patchRequest({
      path: { request_id: item.id }, headers: { "If-Match": String(item.version) },
      body: { goal: goal.trim(), raw_text: raw.trim(), required_tags: tags(tagText), visibility_scope: visibility as "PRIVATE" | "PUBLIC" | "SELECTED_CIRCLES" },
    }),
    onSuccess: saved,
    onError: fail,
  })
  return (
    <div className="market-modal" role="dialog" aria-modal="true" aria-label="编辑需求">
      <form className="market-modal-card market-form" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
        <button type="button" className="modal-close" aria-label="关闭编辑" onClick={close}><X /></button>
        <h2>编辑需求</h2>
        <label>目标<input value={goal} onChange={(e) => setGoal(e.target.value)} required maxLength={500} /></label>
        <label>完整描述<textarea value={raw} onChange={(e) => setRaw(e.target.value)} required maxLength={10000} /></label>
        <label>必要标签<input value={tagText} onChange={(e) => setTagText(e.target.value)} /></label>
        <label>可见范围<select value={visibility} onChange={(e) => setVisibility(e.target.value)}><option value="PRIVATE">仅自己</option><option value="PUBLIC">公开</option><option value="SELECTED_CIRCLES">指定圈子</option></select></label>
        <button className="primary" disabled={save.isPending}>保存新版本</button>
      </form>
    </div>
  )
}
