/* 三板块 editor ({n:"cards", p:{board?, prefill?, proposalId?}}): 在做什么 / 希望获得什么帮助 / 我能提供什么帮助,
   saved together with If-Match. A Tiros prefill (memory proposal) arrives as p.prefill + p.proposalId: saving approves
   the proposal first and then writes what is on screen, so the user's edits win. */
import { useQueryClient } from "@tanstack/react-query"
import { useEffect, useRef, useState } from "react"
import {
  AgentService,
  type CanOfferBoard,
  type DoingBoard,
  type HelpWantedBoard,
  type OfferItem,
  PersonaService,
  type ProfileCards,
} from "@/client"
import { ifMatch } from "../../api/base"
import { useMe } from "../../api/me"
import { Ico } from "../../core/icons"
import {
  ErrorBlank,
  Loading,
  NavBar,
  NRow,
  PillBtn,
  TRow,
} from "../../core/kit"
import { confirmDialog, openPicker, openPrompt, toast } from "../../core/layers"
import { type Route, useNav } from "../../core/nav"
import "./people.css"
import {
  ensurePublishConsent,
  errText,
  hasPublishConsent,
  OFFER_LISTS,
  type OfferKey,
  pk,
  statusOf,
  useMyCards,
} from "./people"

const STATUS: NonNullable<DoingBoard["status"]>[] = [
  "探索方向",
  "寻找想法",
  "组建团队",
  "已有项目",
]
const PROGRESS: NonNullable<DoingBoard["progress"]>[] = [
  "想法",
  "验证中",
  "开发中",
  "已上线",
]
type HelpOpt = NonNullable<HelpWantedBoard["options"]>[number]
const HELP: HelpOpt[] = ["找合伙人", "招募成员", "找用户", "求建议", "求资源"]
const MAX_ITEMS = 5
const SUMMARY_MAX = 300

interface Draft {
  doing: DoingBoard
  help: HelpWantedBoard
  offerSummary: string
  offer: Record<OfferKey, OfferItem[]>
  visibility: "PUBLIC" | "PRIVATE"
}

function toDraft(
  c: (ProfileCards & { visibility?: string }) | null | undefined,
  prefill?: ProfileCards | null,
): Draft {
  const pick = <T,>(a: T | undefined, b: T | undefined) =>
    ({ ...(a ?? {}), ...(b ?? {}) }) as T
  const doing = pick<DoingBoard>(c?.doing, prefill?.doing)
  const help = pick<HelpWantedBoard>(c?.help_wanted, prefill?.help_wanted)
  const offer = pick<CanOfferBoard>(c?.can_offer, prefill?.can_offer)
  return {
    doing: {
      summary: doing.summary ?? "",
      status: doing.status ?? null,
      project: doing.project ?? "",
      progress: doing.progress ?? null,
      role: doing.role ?? "",
    },
    help: { options: [...(help.options ?? [])], note: help.note ?? "" },
    offerSummary: offer.summary ?? "",
    offer: {
      projects: [...(offer.projects ?? [])],
      competitions: [...(offer.competitions ?? [])],
      internships: [...(offer.internships ?? [])],
      works: [...(offer.works ?? [])],
    },
    visibility: c?.visibility === "PRIVATE" ? "PRIVATE" : "PUBLIC",
  }
}

const isUrl = (v: string) => /^https?:\/\/\S+$/i.test(v)

export function CardsScreen({ r }: { r: Route }) {
  const me = useMe()
  const nav = useNav()
  const qc = useQueryClient()
  const cards = useMyCards()
  const prefill = (r.p?.prefill as ProfileCards | undefined) ?? null
  const proposalId = typeof r.p?.proposalId === "string" ? r.p.proposalId : null
  const [draft, setDraft] = useState<Draft | null>(null)
  const [base, setBase] = useState("")
  const [saving, setSaving] = useState(false)
  const [showDoingMore, setShowDoingMore] = useState(false)
  const [showOfferMore, setShowOfferMore] = useState(false)
  const scrollRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!cards.data || draft) return
    const d = toDraft(cards.data, prefill)
    setDraft(d)
    setBase(JSON.stringify(toDraft(cards.data)))
    if (
      d.doing.status ||
      d.doing.project ||
      d.doing.progress ||
      d.doing.role
    )
      setShowDoingMore(true)
    if (OFFER_LISTS.some(([k]) => d.offer[k].length > 0)) setShowOfferMore(true)
  }, [cards.data, draft, prefill])

  const board = typeof r.p?.board === "string" ? r.p.board : null
  const jumped = useRef(false)
  useEffect(() => {
    if (!draft || !board || jumped.current) return
    jumped.current = true
    const el = scrollRef.current?.querySelector<HTMLElement>(`#pc-${board}`)
    if (el && scrollRef.current)
      scrollRef.current.scrollTop = Math.max(0, el.offsetTop - 110)
  }, [draft, board])

  const dirty = !!draft && (JSON.stringify(draft) !== base || !!proposalId)
  const set = (f: (d: Draft) => Draft) => setDraft((d) => (d ? f(d) : d))

  const back = async () => {
    if (
      dirty &&
      !(await confirmDialog({
        title: "放弃这次修改？",
        msg: "还没有保存的内容会丢失。",
        ok: "放弃",
        cancel: "继续编辑",
        danger: true,
      }))
    )
      return
    void nav.pop()
  }

  const save = async () => {
    if (!draft || !cards.data) return
    let visibility = draft.visibility
    if (
      visibility === "PUBLIC" &&
      !hasPublishConsent() &&
      !(await ensurePublishConsent("cards"))
    )
      visibility = "PRIVATE"
    setSaving(true)
    try {
      let version = cards.data.version
      if (proposalId) {
        try {
          await AgentService.approveMemoryProposal({
            path: { proposal_id: proposalId },
            throwOnError: true,
          })
        } catch (e) {
          if (statusOf(e) !== 404 && statusOf(e) !== 409) throw e
        }
        version = (await PersonaService.getMyCards({ throwOnError: true })).data
          .version
      }
      const d = draft
      const res = (
        await PersonaService.putMyCards({
          headers: ifMatch(version),
          throwOnError: true,
          body: {
            doing: {
              summary: d.doing.summary?.trim() || null,
              status: d.doing.status ?? null,
              project: d.doing.project?.trim() || null,
              progress: d.doing.progress ?? null,
              role: d.doing.role?.trim() || null,
            },
            help_wanted: {
              options: d.help.options ?? [],
              note: d.help.note?.trim() || null,
            },
            can_offer: {
              summary: d.offerSummary.trim() || null,
              ...d.offer,
            },
            visibility,
          },
        })
      ).data
      qc.setQueryData(pk.cards, res)
      void qc.invalidateQueries({ queryKey: pk.tags })
      void qc.invalidateQueries({ queryKey: pk.page(me.id) })
      toast(visibility === "PUBLIC" ? "已保存" : "已保存，仅自己可见", "check")
      void nav.pop()
    } catch (e) {
      if (statusOf(e) === 412) void qc.invalidateQueries({ queryKey: pk.cards })
      toast(errText(e))
    } finally {
      setSaving(false)
    }
  }

  if (!draft)
    return (
      <>
        <NavBar t="三板块" />
        <div className="scroll set-scroll">
          {cards.isError ? (
            <ErrorBlank
              error={cards.error}
              retry={() => void cards.refetch()}
            />
          ) : (
            <Loading />
          )}
        </div>
      </>
    )

  const pickOne = async <T extends string>(
    title: string,
    opts: T[],
    cur: T | null | undefined,
  ) => {
    const v = await openPicker<T | "__none">(
      title,
      [
        ...opts.map((o) => ({ id: o, label: o })),
        { id: "__none" as const, label: "不填" },
      ],
      (cur ?? "__none") as T | "__none",
    )
    return v === null ? undefined : v === "__none" ? null : v
  }
  const text = async (
    title: string,
    value: string,
    max: number,
    placeholder?: string,
    multiline?: boolean,
  ) => {
    const v = await openPrompt({ title, value, max, placeholder, multiline })
    return v
  }
  const addItem = async (k: OfferKey, label: string, at?: number) => {
    const cur = at === undefined ? undefined : draft.offer[k][at]
    const t = await text(
      cur ? `修改${label}` : `添加${label}`,
      cur?.text ?? "",
      200,
      k === "works" ? "作品名称" : "一句话写清楚做了什么",
    )
    if (!t) return
    let url = cur?.url ?? null
    if (k === "works") {
      const u = await openPrompt({
        title: "作品链接（选填）",
        value: url ?? "",
        max: 300,
        placeholder: "https://",
        ok: "完成",
        validate: (v) =>
          !v || isUrl(v) ? null : "链接需以 http:// 或 https:// 开头",
      })
      if (u === null) return
      url = u || null
    }
    set((d) => {
      const xs = [...d.offer[k]]
      if (at === undefined) xs.push({ text: t, url })
      else xs[at] = { text: t, url }
      return { ...d, offer: { ...d.offer, [k]: xs } }
    })
  }
  const d = draft

  return (
    <>
      <NavBar
        t="三板块"
        onBack={() => void back()}
        right={
          <PillBtn
            label={saving ? "正在保存" : "保存"}
            disabled={!dirty || saving}
            onClick={() => void save()}
          />
        }
      />
      <div className="scroll set-scroll pp-cards" ref={scrollRef}>
        {proposalId ? (
          <p className="foot pp-prefill">
            根据你和 Tiro 的对话预填了内容（AI
            辅助生成），请核对后再保存，保存后才会生效。
          </p>
        ) : null}
        <div className="cap" id="pc-doing">
          在做什么
          <span className="cap-r">
            {(d.doing.summary ?? "").length}/{SUMMARY_MAX}
          </span>
        </div>
        <div className="pp-ta-box">
          <textarea
            className="pp-ta"
            rows={3}
            maxLength={SUMMARY_MAX}
            value={d.doing.summary ?? ""}
            placeholder="用几句话自然描述你现在在做什么、擅长什么方向或经历…"
            onChange={(e) => {
              const v = e.target.value
              set((x) => ({ ...x, doing: { ...x.doing, summary: v } }))
            }}
          />
        </div>
        <button
          type="button"
          className="pp-fold-btn press"
          onClick={() => setShowDoingMore((v) => !v)}
        >
          <span>
            {showDoingMore
              ? "收起项目阶段与角色（选填）"
              : "补充项目阶段与角色（选填）"}
          </span>
          <Ico n="chev" c={`pp-fold-ic ${showDoingMore ? "open" : ""}`} />
        </button>
        {showDoingMore ? (
          <div className="glist">
            <NRow
              t="创业状态"
              val={d.doing.status ?? "未选择"}
              onClick={async () => {
                const v = await pickOne("创业状态", STATUS, d.doing.status)
                if (v !== undefined)
                  set((x) => ({ ...x, doing: { ...x.doing, status: v } }))
              }}
            />
            <NRow
              t="当前项目"
              val={d.doing.project || "未填写"}
              onClick={async () => {
                const v = await text(
                  "当前项目",
                  d.doing.project ?? "",
                  30,
                  "项目名称，30 字以内",
                )
                if (v !== null)
                  set((x) => ({ ...x, doing: { ...x.doing, project: v } }))
              }}
            />
            <NRow
              t="项目进度"
              val={d.doing.progress ?? "未选择"}
              onClick={async () => {
                const v = await pickOne("项目进度", PROGRESS, d.doing.progress)
                if (v !== undefined)
                  set((x) => ({ ...x, doing: { ...x.doing, progress: v } }))
              }}
            />
            <NRow
              t="我的角色"
              val={d.doing.role || "未填写"}
              onClick={async () => {
                const v = await text(
                  "我的角色",
                  d.doing.role ?? "",
                  30,
                  "如 产品、前端、设计",
                )
                if (v !== null)
                  set((x) => ({ ...x, doing: { ...x.doing, role: v } }))
              }}
            />
          </div>
        ) : null}

        <div className="cap" id="pc-help">
          希望获得什么帮助
          <span className="cap-r">
            {(d.help.note ?? "").length}/{SUMMARY_MAX}
          </span>
        </div>
        <div className="pp-ta-box">
          <textarea
            className="pp-ta"
            rows={3}
            maxLength={SUMMARY_MAX}
            value={d.help.note ?? ""}
            placeholder="说说你最近在找什么人、什么资源或需要什么帮助…"
            onChange={(e) => {
              const v = e.target.value
              set((x) => ({ ...x, help: { ...x.help, note: v } }))
            }}
          />
        </div>
        <div className="cap pp-subcap">
          快捷标签（选填）<span className="cap-r">可多选</span>
        </div>
        <div className="tags pp-opts">
          {HELP.map((o) => {
            const on = !!d.help.options?.includes(o)
            return (
              <button
                type="button"
                key={o}
                className={`tag press ${on ? "sel" : ""}`}
                aria-pressed={on}
                onClick={() =>
                  set((x) => {
                    const opts = x.help.options ?? []
                    return {
                      ...x,
                      help: {
                        ...x.help,
                        options: on
                          ? opts.filter((y) => y !== o)
                          : [...opts, o],
                      },
                    }
                  })
                }
              >
                {on ? <Ico n="check" /> : null}
                {o}
              </button>
            )
          })}
        </div>

        <div className="cap" id="pc-offer">
          我能提供什么帮助
          <span className="cap-r">
            {d.offerSummary.length}/{SUMMARY_MAX}
          </span>
        </div>
        <div className="pp-ta-box">
          <textarea
            className="pp-ta"
            rows={3}
            maxLength={SUMMARY_MAX}
            value={d.offerSummary}
            placeholder="说说你能给社群里的大家提供什么帮助、经验、能力或资源…"
            onChange={(e) => {
              const v = e.target.value
              set((x) => ({ ...x, offerSummary: v }))
            }}
          />
        </div>
        <button
          type="button"
          className="pp-fold-btn press"
          onClick={() => setShowOfferMore((v) => !v)}
        >
          <span>
            {showOfferMore
              ? "收起过往项目 / 作品链接（选填）"
              : "补充过往项目 / 作品链接（选填）"}
          </span>
          <Ico n="chev" c={`pp-fold-ic ${showOfferMore ? "open" : ""}`} />
        </button>
        {showOfferMore
          ? OFFER_LISTS.map(([k, short, label]) => {
              const xs = d.offer[k]
              return (
                <div key={k} className="pp-offer">
                  <div className="cap pp-subcap">
                    {label}
                    <span className="cap-r">
                      {xs.length}/{MAX_ITEMS}
                    </span>
                  </div>
                  <div className="glist tags-edit">
                    {xs.map((it, i) => (
                      <div className="row" key={`${k}${i}`}>
                        <button
                          type="button"
                          className="tx pp-tx"
                          onClick={() => void addItem(k, short, i)}
                        >
                          <b className="pp-wrap">{it.text}</b>
                          {it.url ? (
                            <small className="mono-s">{it.url}</small>
                          ) : null}
                        </button>
                        <button
                          type="button"
                          className="icon-btn rm"
                          aria-label={`移除 ${it.text}`}
                          onClick={() =>
                            set((x) => ({
                              ...x,
                              offer: {
                                ...x.offer,
                                [k]: x.offer[k].filter((_, j) => j !== i),
                              },
                            }))
                          }
                        >
                          <Ico n="minus" />
                        </button>
                      </div>
                    ))}
                    {xs.length < MAX_ITEMS ? (
                      <button
                        type="button"
                        className="row press add"
                        onClick={() => void addItem(k, short)}
                      >
                        <span className="tx">
                          <b>添加{short}</b>
                        </span>
                        <Ico n="plus" c="chev" />
                      </button>
                    ) : null}
                  </div>
                </div>
              )
            })
          : null}

        <div className="glist pp-gap">
          <TRow
            t="公开三板块"
            sub="关闭后只有你能看到"
            on={d.visibility === "PUBLIC"}
            onChange={(on) =>
              set((x) => ({ ...x, visibility: on ? "PUBLIC" : "PRIVATE" }))
            }
          />
        </div>
        <p className="foot">
          公开后，能打开你主页的人都能看到；Tiro 找人时也会参考这些内容。
        </p>
      </div>
    </>
  )
}
