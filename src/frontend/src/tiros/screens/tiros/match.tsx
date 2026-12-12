/* Find-people results in the conversation (V9 reqCard / candCard): the published request's match run, its
   candidates with the reasons, and the invitation (POST /connections). The candidate list carries the offer, not
   its owner, so a candidate opens its details here instead of a person page (a backend gap, see the report). */
import {
  type QueryClient,
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { type FormEvent, useState } from "react"
import {
  type AgentMessagePublic,
  type ConnectionPublic,
  MarketplaceService,
  type MatchCandidatePublic,
  type RequestPublic,
} from "@/client"
import { ifMatch } from "../../api/base"
import { Orb } from "../../core/bot"
import { Ico } from "../../core/icons"
import { Av, errorText, Field, TagChip } from "../../core/kit"
import {
  closeLayer,
  confirmDialog,
  type MenuItem,
  openMenu,
  openPrompt,
  openSheet,
  toast,
} from "../../core/layers"
import { useNav } from "../../core/nav"
import { clientId, fmtTime } from "../../core/util"
import {
  agentErrorText,
  ak,
  latestRun,
  setLatestRun,
  useConnections,
  useRequest,
} from "./data"
import { Inst, PersonAv, type PersonBits, personRoute } from "./person"

const TIMES = ["每周约 3 小时", "每周约 6 小时", "每周约 10 小时", "时间可商量"]

/** the offer's owner, when their page is public and recommendable (null otherwise) */
function ownerOf(c: MatchCandidatePublic): PersonBits | null {
  return c.user_id && c.display_name
    ? {
        userId: c.user_id,
        name: c.display_name,
        handle: c.handle,
        avatarMediaId: c.avatar_media_id,
        institution: c.institution,
        headline: c.headline,
      }
    : null
}

function InviteForm({
  qc,
  req,
  runId,
  c,
}: {
  qc: QueryClient
  req: RequestPublic
  runId: string
  c: MatchCandidatePublic
}) {
  const who = ownerOf(c)
  const [what, setWhat] = useState("")
  const [time, setTime] = useState(TIMES[1])
  const [busy, setBusy] = useState(false)
  const [key] = useState(() => clientId())
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    const v = what.trim()
    if (!v) {
      toast("写一下想一起做什么")
      return
    }
    if (busy) return
    setBusy(true)
    try {
      await MarketplaceService.postConnection({
        headers: { "Idempotency-Key": key },
        body: {
          request_id: req.id,
          candidate_id: c.candidate_id,
          match_run_id: runId,
          initial_message: `${v}（${time}）`,
        },
        throwOnError: true,
      })
      await qc.invalidateQueries({ queryKey: ak.conns })
      void closeLayer()
      toast("邀请已发送", "check")
    } catch (err) {
      toast(errorText(err))
    } finally {
      setBusy(false)
    }
  }
  return (
    <form id="pa-inv" onSubmit={submit}>
      <div className="crow compact pa-inv-who">
        {who ? <PersonAv p={who} /> : <Av name={c.title} id={c.offer_id} />}
        <div className="mid">
          <div className="nm">
            <b>{who ? who.name : c.title}</b>
          </div>
          <div className="pv">
            {who ? (
              <>
                <Inst p={who} />
                {who.institution ? " · " : null}
                {c.title}
              </>
            ) : (
              [c.location, c.tags.slice(0, 3).join(" · ")]
                .filter(Boolean)
                .join(" · ")
            )}
          </div>
        </div>
      </div>
      <Field
        label="想一起做什么"
        value={what}
        onChange={setWhat}
        placeholder="如 一起完成课程大作业的前端部分"
        max={80}
        autoFocus
      />
      <div className="field">
        <span>每周投入</span>
        <div className="tags">
          {TIMES.map((t) => (
            <TagChip
              key={t}
              label={t}
              pressed={t === time}
              cls={t === time ? "sel" : "line"}
              onClick={() => setTime(t)}
            />
          ))}
        </div>
      </div>
    </form>
  )
}

function CandDetail({ c }: { c: MatchCandidatePublic }) {
  return (
    <div className="pa-cand-detail">
      <div className="card">
        {c.description ? <h3 className="pa-cd-t">{c.title}</h3> : null}
        <p className="body-t">{c.description || c.title}</p>
        {c.tags.length || c.location ? (
          <div className="meta-tags" style={{ marginTop: 12 }}>
            {c.location ? <span className="mtag">{c.location}</span> : null}
            {c.tags.map((t) => (
              <span key={t} className="mtag">
                {t}
              </span>
            ))}
          </div>
        ) : null}
      </div>
      {c.reasons.length ? (
        <>
          <div className="cap">为什么推荐</div>
          <ul className="pa-reasons">
            {c.reasons.map((r) => (
              <li key={r.code + r.text}>{r.text}</li>
            ))}
          </ul>
        </>
      ) : null}
      <p className="ai-mark">AI 生成 · 由你确认后，才会联系对方</p>
    </div>
  )
}

function Cand({
  c,
  conn,
  onInvite,
}: {
  c: MatchCandidatePublic
  conn: ConnectionPublic | undefined
  onInvite: () => void
}) {
  const nav = useNav()
  const who = ownerOf(c)
  const sub = [c.location, c.tags.slice(0, 3).join(" · ")]
    .filter(Boolean)
    .join(" · ")
  const why =
    c.reasons
      .map((r) => r.text)
      .filter(Boolean)
      .join("；") ||
    c.description ||
    ""
  let act = (
    <button type="button" className="btn primary sm press" onClick={onInvite}>
      邀请协作
    </button>
  )
  if (conn?.status === "ACCEPTED")
    act = (
      <button
        type="button"
        className="btn line sm press"
        onClick={() =>
          void nav.push({ n: "chat", id: conn.id, p: { kind: "conn" } })
        }
      >
        私信
      </button>
    )
  else if (conn?.status === "PENDING")
    act = (
      <span className="state">
        <Ico n="clock" />
        等待回复
      </span>
    )
  else if (conn)
    act = (
      <span className="state">
        {conn.status === "DECLINED" ? "已婉拒" : "已结束"}
      </span>
    )
  else if (c.can_invite === false)
    act = <span className="state">暂不接受邀请</span>
  return (
    <div className="cand">
      {who ? (
        <button
          type="button"
          className="pcell"
          onClick={() => void nav.push(personRoute(who))}
        >
          <PersonAv p={who} />
          <span className="nm">
            <b>{who.name}</b>
            {who.institution || who.headline ? (
              <small>
                <Inst p={who} />
                {who.institution && who.headline ? " · " : null}
                {who.headline}
              </small>
            ) : null}
          </span>
        </button>
      ) : (
        <button
          type="button"
          className="pcell"
          onClick={() =>
            openSheet({
              title: "推荐详情",
              left: null,
              right: { label: "完成" },
              children: <CandDetail c={c} />,
            })
          }
        >
          <Av name={c.title} id={c.offer_id} />
          <span className="nm">
            <b>{c.title}</b>
            {sub ? <small>{sub}</small> : null}
          </span>
        </button>
      )}
      {why ? <p className="why">{why}</p> : null}
      <div className="act">{act}</div>
    </div>
  )
}

export function Searching({ q }: { q?: string }) {
  return (
    <div className="req" role="status">
      <div className="req-top">
        <b>
          <Orb state="searching" size={20} />
          正在找
        </b>
      </div>
      {q ? <p className="req-q">{q}</p> : null}
    </div>
  )
}

/** results under an agent reply: content_json.match_run_id, or match_request_id when matching failed on publish */
export function MatchCard({ msg }: { msg: AgentMessagePublic }) {
  const cj = (msg.content_json ?? {}) as {
    match_run_id?: string
    match_request_id?: string
  }
  return (
    <MatchRunCard
      runId={cj.match_run_id ?? null}
      requestId={cj.match_request_id ?? null}
      idem={`pa-match:${msg.run_id ?? msg.id}`}
      at={msg.created_at}
    />
  )
}

/** a request's match run as V9's reqCard; with only a request id it starts the run once (idempotent by `idem`) */
export function MatchRunCard({
  runId,
  requestId,
  idem,
  at,
}: {
  runId: string | null
  requestId: string | null
  idem: string
  at: string
}) {
  const qc = useQueryClient()
  const [picked, setPicked] = useState<string | null>(() =>
    runId ? latestRun(runId) : null,
  )
  const made = useQuery({
    queryKey: ak.matchFor(requestId ?? "", idem),
    enabled: !picked && !!requestId,
    staleTime: Number.POSITIVE_INFINITY,
    queryFn: async () =>
      (
        await MarketplaceService.postMatchRun({
          path: { request_id: String(requestId) },
          headers: { "Idempotency-Key": idem },
          throwOnError: true,
        })
      ).data,
  })
  const first = runId ?? made.data?.id ?? null
  const rid = picked ?? (made.data ? latestRun(made.data.id) : null)
  const run = useQuery({
    queryKey: ak.matchRun(rid ?? ""),
    enabled: !!rid,
    queryFn: async () =>
      (
        await MarketplaceService.getMatchRun({
          path: { run_id: String(rid) },
          throwOnError: true,
        })
      ).data,
    refetchInterval: (q) =>
      q.state.data && !["COMPLETED", "FAILED"].includes(q.state.data.status)
        ? 1500
        : false,
  })
  const req = useRequest(run.data?.request_id ?? requestId)
  const done = run.data?.status === "COMPLETED"
  const res = useInfiniteQuery({
    queryKey: ak.matchResults(rid ?? ""),
    enabled: !!rid && done,
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam }) =>
      (
        await MarketplaceService.listMatchResults({
          path: { run_id: String(rid) },
          query: pageParam ? { limit: 10, cursor: pageParam } : { limit: 10 },
          throwOnError: true,
        })
      ).data,
    getNextPageParam: (p) => (p.has_more ? p.next_cursor : null),
  })
  const conns = useConnections()

  const r = req.data
  if (made.isError || run.isError || res.isError)
    return (
      <div className="req">
        <div className="req-top">
          <b>
            <Ico n="search" />
            结果没有加载出来
          </b>
        </div>
        <div className="row2 rc-acts">
          <button
            type="button"
            className="btn gray sm press"
            onClick={() => {
              void made.refetch()
              void run.refetch()
              void res.refetch()
            }}
          >
            重试
          </button>
        </div>
      </div>
    )
  if (!rid || !r || !done || res.isPending) return <Searching />

  const rerun = async (req2: RequestPublic) => {
    const m = (
      await MarketplaceService.postMatchRun({
        path: { request_id: req2.id },
        headers: { "Idempotency-Key": clientId() },
        throwOnError: true,
      })
    ).data
    if (first) setLatestRun(first, m.id)
    setPicked(m.id)
  }
  const refreshReq = () => {
    void qc.invalidateQueries({ queryKey: ak.request(r.id) })
    void qc.invalidateQueries({ queryKey: ak.requests })
  }
  const edit = async () => {
    const old = r.raw_text || r.goal
    const v = await openPrompt({
      title: "修改需求",
      value: old,
      multiline: true,
      max: 500,
      ok: "重新找",
      validate: (s) => (s ? null : "需求不能为空"),
    })
    if (v == null || v === old) return
    try {
      const nr = (
        await MarketplaceService.patchRequest({
          path: { request_id: r.id },
          headers: ifMatch(r.version),
          body: { raw_text: v, goal: v.slice(0, 500) },
          throwOnError: true,
        })
      ).data
      if (nr.status === "OPEN") await rerun(nr)
      toast("已修改需求")
    } catch (e) {
      toast(agentErrorText(e))
    } finally {
      refreshReq()
    }
  }
  const widen = async () => {
    try {
      const nr = (
        await MarketplaceService.patchRequest({
          path: { request_id: r.id },
          headers: ifMatch(r.version),
          body: { remote_allowed: true },
          throwOnError: true,
        })
      ).data
      if (nr.status === "OPEN") await rerun(nr)
      toast("已放宽到不限地点")
    } catch (e) {
      toast(agentErrorText(e))
    } finally {
      refreshReq()
    }
  }
  const setStatus = async (to: "pause" | "activate" | "cancel") => {
    try {
      if (to === "pause")
        await MarketplaceService.pauseRequest({
          path: { request_id: r.id },
          throwOnError: true,
        })
      else if (to === "activate")
        await MarketplaceService.activateRequest({
          path: { request_id: r.id },
          throwOnError: true,
        })
      else
        await MarketplaceService.cancelRequest({
          path: { request_id: r.id },
          throwOnError: true,
        })
      toast(to === "pause" ? "已暂停" : to === "activate" ? "继续找" : "不找了")
    } catch (e) {
      toast(errorText(e))
    } finally {
      refreshReq()
    }
  }
  const live = r.status === "OPEN" || r.status === "PAUSED"
  const menu = (el: HTMLElement) => {
    const items: MenuItem[] = [
      { icon: "edit", label: "修改需求", onClick: () => void edit() },
      r.status === "PAUSED"
        ? {
            icon: "play",
            label: "继续找",
            onClick: () => void setStatus("activate"),
          }
        : {
            icon: "pause",
            label: "暂停",
            onClick: () => void setStatus("pause"),
          },
      "sep",
      {
        icon: "close",
        label: "不找了",
        danger: true,
        onClick: () =>
          void confirmDialog({
            title: "不找了？",
            msg: "这条需求会取消，已经发出的邀请不受影响。",
            ok: "不找了",
            danger: true,
          }).then((ok) => {
            if (ok) void setStatus("cancel")
          }),
      },
    ]
    openMenu(el, items, { label: "找人需求的操作" })
  }
  const more = live ? (
    <button
      type="button"
      className="more press"
      aria-label="更多操作"
      aria-haspopup="menu"
      onClick={(e) => menu(e.currentTarget)}
    >
      <Ico n="more" />
    </button>
  ) : null

  if (r.status === "CANCELLED")
    return (
      <div className="req muted">
        <div className="req-top">
          <b>
            <Ico n="close" />
            已取消
          </b>
        </div>
        <p className="req-q">{r.goal || r.raw_text}</p>
      </div>
    )

  const items = res.data.pages.flatMap((p) => p.items)
  const byCand = new Map<string, ConnectionPublic>()
  for (const x of conns.data ?? []) {
    byCand.set(x.candidate_id, x)
    byCand.set(`${x.request_id}:${x.offer_id}`, x)
  }
  const invite = (c: MatchCandidatePublic) =>
    openSheet({
      title: "邀请协作",
      right: { label: "发送", form: "pa-inv" },
      lead: "对方接受后，你们就可以开始聊天。",
      children: <InviteForm qc={qc} req={r} runId={String(rid)} c={c} />,
    })

  if (!items.length)
    return (
      <div className="req">
        <div className="req-top">
          <b>
            <Ico n={r.status === "PAUSED" ? "pause" : "search"} />
            {r.status === "PAUSED" ? "已暂停" : "暂时没找到"}
          </b>
          {more}
        </div>
        <p className="req-q" style={{ color: "var(--sub)" }}>
          目前还没有人公开这项能力，可以放宽范围或换个说法。
        </p>
        {live ? (
          <div className="row2" style={{ marginTop: 12 }}>
            {!r.remote_allowed ? (
              <button
                type="button"
                className="btn tinted sm press"
                onClick={() => void widen()}
              >
                放宽范围
              </button>
            ) : null}
            <button
              type="button"
              className="btn gray sm press"
              onClick={() => void edit()}
            >
              修改需求
            </button>
          </div>
        ) : null}
        <p className="ai-mark">AI 生成</p>
      </div>
    )

  return (
    <div className="req found">
      <div className="req-top">
        <b>
          {r.status === "PAUSED" ? <Ico n="pause" /> : null}
          {r.status === "PAUSED" ? "已暂停 · " : ""}找到{" "}
          {run.data?.candidate_count || items.length} 位 ·{" "}
          {fmtTime(run.data?.completed_at ?? at)}
        </b>
        {more}
      </div>
      {first && rid !== first ? (
        <p className="req-q">{r.goal || r.raw_text}</p>
      ) : null}
      <div className="cands">
        {items.map((c) => (
          <Cand
            key={c.candidate_id}
            c={c}
            conn={
              byCand.get(c.candidate_id) ?? byCand.get(`${r.id}:${c.offer_id}`)
            }
            onInvite={() => invite(c)}
          />
        ))}
      </div>
      {res.hasNextPage ? (
        <button
          type="button"
          className="link pa-more-c"
          disabled={res.isFetchingNextPage}
          onClick={() => void res.fetchNextPage()}
        >
          {res.isFetchingNextPage ? "正在加载…" : "查看更多"}
        </button>
      ) : null}
      <p className="ai-mark">AI 生成 · 由你确认后，才会联系对方</p>
    </div>
  )
}
