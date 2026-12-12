/* 记忆 (confirmed memories by kind, then 待确认: the agent's proposals), 人设 (the agent's communication style,
   one private text of at most 600 characters, shown line by line as V9 does) and their full-text editor. */
import { useQueryClient } from "@tanstack/react-query"
import { Fragment, type ReactNode, useEffect, useState } from "react"
import {
  AgentService,
  type MemoryItemPublic,
  type MemoryProposalPublic,
} from "@/client"
import {
  Blank,
  Circle,
  ErrorBlank,
  Loading,
  NavBar,
  PillBtn,
} from "../../core/kit"
import {
  confirmDialog,
  type MenuItem,
  openAlert,
  openMenu,
  openPrompt,
  toast,
} from "../../core/layers"
import { type Route, useNav } from "../../core/nav"
import { fmtDate } from "../../core/util"
import {
  agentErrorText,
  ak,
  memText,
  STYLE_MAX,
  savePreference,
  useMemories,
  usePreference,
  useProposals,
} from "./data"
import { useAgentIdentity } from "./look"

function download(name: string, text: string) {
  const url = URL.createObjectURL(
    new Blob([text], { type: "text/markdown;charset=utf-8" }),
  )
  const a = document.createElement("a")
  a.href = url
  a.download = name
  a.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
}

const KINDS: [string, string][] = [
  ["SEMANTIC", "关于我"],
  ["EPISODIC", "经历"],
  ["RELATIONSHIP", "关系"],
]
const PENDING = "待确认"

function memoryMarkdown(
  mems: MemoryItemPublic[],
  pending: MemoryProposalPublic[],
) {
  const out: string[] = []
  for (const [k, title] of KINDS) {
    const rows = mems.filter(
      (m) =>
        m.memory_type === k ||
        (k === "SEMANTIC" && !KINDS.some(([x]) => x === m.memory_type)),
    )
    if (!rows.length && k !== "SEMANTIC") continue
    out.push(
      `${out.length ? "\n## " : "# "}${title}`,
      ...rows.map((m) => `- ${memText(m.content)}`),
    )
  }
  if (pending.length)
    out.push(
      `\n## ${PENDING}`,
      ...pending.map((p) => `- ${memText(p.content)}`),
    )
  return `${out.join("\n")}\n`
}

function Rows({ children, empty }: { children: ReactNode[]; empty?: boolean }) {
  if (empty || !children.length)
    return (
      <div className="row">
        <span className="tx">
          <b className="dim">暂无</b>
        </span>
      </div>
    )
  return <>{children}</>
}

export function MemoryScreen() {
  const qc = useQueryClient()
  const agent = useAgentIdentity()
  const mems = useMemories()
  const pend = useProposals("PENDING")
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ak.memories })
    void qc.invalidateQueries({ queryKey: ak.proposals })
  }

  const add = async () => {
    const v = await openPrompt({
      title: "添加一条记忆",
      multiline: true,
      max: 300,
      placeholder: "如 更喜欢线下面对面讨论",
      hint: `只有你能看到，${agent.name} 找人和回复时会参考`,
      ok: "添加",
      validate: (s) => (s ? null : "写点什么再添加"),
    })
    if (!v) return
    try {
      const p = (
        await AgentService.createMemoryProposal({
          body: {
            memory_type: "SEMANTIC",
            content: { text: v },
            source_type: "USER",
          },
          throwOnError: true,
        })
      ).data
      await AgentService.approveMemoryProposal({
        path: { proposal_id: p.id },
        throwOnError: true,
      })
      toast("已添加", "check")
    } catch (e) {
      toast(agentErrorText(e))
    } finally {
      refresh()
    }
  }
  const more = (el: HTMLElement) =>
    openMenu(
      el,
      [
        { icon: "plus", label: "添加一条", onClick: () => void add() },
        {
          icon: "download",
          label: "导出 .md",
          onClick: () =>
            download(
              "记忆.md",
              memoryMarkdown(mems.data ?? [], pend.data ?? []),
            ),
        },
      ],
      { label: "记忆的更多操作" },
    )

  const itemMenu = (el: HTMLElement, m: MemoryItemPublic) => {
    const text = memText(m.content)
    const items: MenuItem[] = [
      {
        icon: "edit",
        label: "编辑",
        onClick: async () => {
          const v = await openPrompt({
            title: "编辑记忆",
            value: text,
            multiline: true,
            max: 300,
            hint: "改好的内容先放进「待确认」，确认后替换这一条",
            validate: (s) => (s ? null : "内容不能为空"),
          })
          if (!v || v === text) return
          try {
            await AgentService.correctMemory({
              path: { memory_id: m.id },
              body: { content: { text: v } },
              throwOnError: true,
            })
            toast("已放进待确认")
          } catch (e) {
            toast(agentErrorText(e))
          } finally {
            refresh()
          }
        },
      },
      {
        icon: "info",
        label: "为什么记得",
        onClick: async () => {
          try {
            const x = (
              await AgentService.getMemoryExplanation({
                path: { memory_id: m.id },
                throwOnError: true,
              })
            ).data
            openAlert(
              "为什么记得",
              `${x.why_remembered}\n记住于 ${fmtDate(x.valid_from ?? m.created_at)}`,
              [{ label: "好" }],
            )
          } catch (e) {
            toast(agentErrorText(e))
          }
        },
      },
      "sep",
      {
        icon: "trash",
        label: "删除",
        danger: true,
        onClick: () =>
          openAlert("删除这条记忆？", text, [
            { label: "取消" },
            {
              label: "删除",
              style: "danger",
              onClick: async () => {
                try {
                  await AgentService.revokeMemory({
                    path: { memory_id: m.id },
                    throwOnError: true,
                  })
                  toast("已删除")
                } catch (e) {
                  toast(agentErrorText(e))
                } finally {
                  refresh()
                }
              },
            },
          ]),
      },
    ]
    openMenu(el, items, { label: "这条记忆的操作" })
  }
  const pendMenu = (el: HTMLElement, p: MemoryProposalPublic) => {
    /* optimistic: the guess leaves the 待确认 list at once and comes back if the server says no */
    const decide = async (ok: boolean) => {
      const key = [...ak.proposals, "PENDING"]
      const before = qc.getQueryData<MemoryProposalPublic[]>(key)
      void qc.cancelQueries({ queryKey: key })
      if (before)
        qc.setQueryData(
          key,
          before.filter((x) => x.id !== p.id),
        )
      try {
        if (ok)
          await AgentService.approveMemoryProposal({
            path: { proposal_id: p.id },
            throwOnError: true,
          })
        else
          await AgentService.rejectMemoryProposal({
            path: { proposal_id: p.id },
            throwOnError: true,
          })
        toast(ok ? "已记住" : "已忽略", ok ? "check" : undefined)
      } catch (e) {
        if (before) qc.setQueryData(key, before)
        toast(agentErrorText(e))
      } finally {
        refresh()
      }
    }
    openMenu(
      el,
      [
        { icon: "check", label: "确认属实", onClick: () => void decide(true) },
        {
          icon: "close",
          label: "不对，忽略",
          danger: true,
          onClick: () => void decide(false),
        },
      ],
      { label: "这条猜测的操作" },
    )
  }

  let body: ReactNode
  if (mems.isPending || pend.isPending) body = <Loading />
  else if (mems.isError || pend.isError)
    body = <ErrorBlank error={mems.error ?? pend.error} retry={refresh} />
  else {
    const list = mems.data ?? []
    const known = new Set(KINDS.map(([k]) => k))
    body = (
      <>
        {KINDS.map(([k, title]) => {
          const rows = list.filter(
            (m) =>
              m.memory_type === k ||
              (k === "SEMANTIC" && !known.has(m.memory_type)),
          )
          if (!rows.length && k !== "SEMANTIC") return null
          return (
            <Fragment key={k}>
              <div className="cap">{title}</div>
              <div className="glist mem">
                <Rows>
                  {rows.map((m) => (
                    <button
                      type="button"
                      key={m.id}
                      className="row press"
                      onClick={(e) => itemMenu(e.currentTarget, m)}
                    >
                      <span className="tx">
                        <b>{memText(m.content)}</b>
                      </span>
                    </button>
                  ))}
                </Rows>
              </div>
            </Fragment>
          )
        })}
        <div className="cap">
          {PENDING}
          <span className="cap-note">{agent.name} 的猜测，确认后才会使用</span>
        </div>
        <div className="glist mem pending">
          <Rows>
            {(pend.data ?? []).map((p) => (
              <button
                type="button"
                key={p.id}
                className="row press"
                onClick={(e) => pendMenu(e.currentTarget, p)}
              >
                <span className="tx">
                  <b>{memText(p.content)}</b>
                </span>
              </button>
            ))}
          </Rows>
        </div>
        <p className="foot">
          只有你能看到。{agent.name} 只在你确认后记住，随时可以修改或删除。
        </p>
      </>
    )
  }
  return (
    <>
      <NavBar
        t="记忆"
        right={<Circle icon="more" label="更多" menu onClick={more} />}
      />
      <div className="scroll">{body}</div>
    </>
  )
}

/* ---------------- 人设 ---------------- */
interface Sec {
  title: string
  items: { text: string; line: number }[]
}
function sections(md: string): Sec[] {
  const out: Sec[] = []
  let cur: Sec | null = null
  for (const [i, raw] of md.split("\n").entries()) {
    const l = raw.trim()
    if (!l) continue
    const h = /^#{1,6}\s+(.*)$/.exec(l)
    if (h) {
      cur = { title: h[1].trim(), items: [] }
      out.push(cur)
      continue
    }
    if (!cur) {
      cur = { title: "", items: [] }
      out.push(cur)
    }
    cur.items.push({ text: l.replace(/^[-*+•·]\s+/, ""), line: i })
  }
  return out
}

const ROLE_HINT =
  "# 人设\n- 回复简短，先给结果\n\n## 找人时\n- 只看对方公开的主页标签\n\n## 边界\n- 邀请都由我确认后才发出"

export function RoleScreen() {
  const nav = useNav()
  const qc = useQueryClient()
  const agent = useAgentIdentity()
  const pref = usePreference()
  const style = pref.data?.communication_style ?? ""

  const save = async (next: string, done: string) => {
    try {
      await savePreference(qc, { communication_style: next })
      toast(done)
    } catch (e) {
      toast(agentErrorText(e))
    }
  }
  const lines = style.split("\n")
  const itemMenu = (el: HTMLElement, it: { text: string; line: number }) =>
    openMenu(
      el,
      [
        {
          icon: "edit",
          label: "编辑",
          onClick: async () => {
            const v = await openPrompt({
              title: "编辑人设",
              value: it.text,
              multiline: true,
              max: 120,
              validate: (s) => (s ? null : "内容不能为空"),
            })
            if (!v || v === it.text) return
            const next = [...lines]
            next[it.line] = `- ${v}`
            await save(next.join("\n"), "已保存")
          },
        },
        "sep",
        {
          icon: "trash",
          label: "删除",
          danger: true,
          onClick: () =>
            void confirmDialog({
              title: "删除这一条？",
              msg: it.text,
              ok: "删除",
              danger: true,
            }).then((ok) => {
              if (ok)
                void save(
                  lines.filter((_, i) => i !== it.line).join("\n"),
                  "已删除",
                )
            }),
        },
      ],
      { label: "这一条人设的操作" },
    )
  const more = (el: HTMLElement) =>
    openMenu(
      el,
      [
        {
          icon: "edit",
          label: "编辑全文",
          onClick: () => void nav.push({ n: "memedit", id: "role" }),
        },
        {
          icon: "download",
          label: "导出 .md",
          onClick: () => download("人设.md", `${style || ROLE_HINT}\n`),
        },
        "sep",
        {
          icon: "refresh",
          label: "恢复默认",
          danger: true,
          onClick: () =>
            void confirmDialog({
              title: "恢复默认人设？",
              msg: `会清空你写的人设，${agent.name} 按默认方式回复。`,
              ok: "恢复默认",
              danger: true,
            }).then((ok) => {
              if (ok) void save("", "已恢复默认")
            }),
        },
      ],
      { label: "人设的更多操作" },
    )

  let body: ReactNode
  if (pref.isPending) body = <Loading />
  else if (pref.isError)
    body = <ErrorBlank error={pref.error} retry={() => void pref.refetch()} />
  else if (!style.trim())
    body = (
      <Blank title="还没有写人设">
        写下你希望 {agent.name}{" "}
        怎么和你说话、找人时注意什么，比如「回复简短，先给结果」。
        <div style={{ marginTop: 14 }}>
          <button
            type="button"
            className="btn gray sm"
            onClick={() => void nav.push({ n: "memedit", id: "role" })}
          >
            编辑人设
          </button>
        </div>
      </Blank>
    )
  else
    body = (
      <>
        {sections(style).map((s, i) => (
          <Fragment key={`${s.title}-${i}`}>
            {s.title && s.title !== "人设" ? (
              <div className="cap">{s.title}</div>
            ) : null}
            <div className="glist mem">
              <Rows>
                {s.items.map((it) => (
                  <button
                    type="button"
                    key={it.line}
                    className="row press"
                    onClick={(e) => itemMenu(e.currentTarget, it)}
                  >
                    <span className="tx">
                      <b>{it.text}</b>
                    </span>
                  </button>
                ))}
              </Rows>
            </div>
          </Fragment>
        ))}
        <p className="foot">只有你能看到，最多 {STYLE_MAX} 字。</p>
      </>
    )
  return (
    <>
      <NavBar
        t="人设"
        right={<Circle icon="more" label="更多" menu onClick={more} />}
      />
      <div className="scroll">{body}</div>
    </>
  )
}

/* ---------------- full text: 人设 (id "role") is edited here; 记忆 changes item by item, so it is shown read-only ---------------- */
export function MemEditScreen({ r }: { r: Route }) {
  const role = r.id === "role"
  return role ? <RoleEdit /> : <MemoryText />
}

function RoleEdit() {
  const nav = useNav()
  const qc = useQueryClient()
  const pref = usePreference()
  const [text, setText] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (text == null && pref.data) setText(pref.data.communication_style)
  }, [text, pref.data])
  const cur = text ?? ""
  const over = cur.trim().length > STYLE_MAX
  const dirty =
    text != null && pref.data != null && cur !== pref.data.communication_style
  const save = async () => {
    if (busy || text == null) return
    if (over) {
      toast(`人设最多 ${STYLE_MAX} 字，现在是 ${cur.trim().length} 字`)
      return
    }
    setBusy(true)
    try {
      await savePreference(qc, { communication_style: cur.replace(/\r/g, "") })
      toast("已保存", "check")
      void nav.pop()
    } catch (e) {
      toast(agentErrorText(e))
    } finally {
      setBusy(false)
    }
  }
  const back = () => {
    if (!dirty) {
      void nav.pop()
      return
    }
    openAlert("放弃对人设的修改？", "返回后，这次的修改不会保存。", [
      { label: "继续编辑" },
      { label: "放弃修改", style: "danger", onClick: () => void nav.pop() },
    ])
  }
  return (
    <>
      <NavBar
        t="编辑人设"
        s="Markdown"
        onBack={back}
        right={
          <PillBtn
            label="保存"
            onClick={() => void save()}
            disabled={busy || text == null}
          />
        }
      />
      <div className="scroll">
        {pref.isError ? (
          <ErrorBlank error={pref.error} retry={() => void pref.refetch()} />
        ) : (
          <>
            <textarea
              className="md-edit"
              spellCheck={false}
              aria-label="人设 Markdown 全文"
              placeholder={ROLE_HINT}
              value={cur}
              disabled={text == null}
              onChange={(e) => setText(e.target.value)}
            />
            <p className={`foot pa-count${over ? " err" : ""}`}>
              {cur.trim().length}/{STYLE_MAX}
              {over ? "，超出了，删掉一些再保存" : ""}
            </p>
          </>
        )}
      </div>
    </>
  )
}

function MemoryText() {
  const mems = useMemories()
  const pend = useProposals("PENDING")
  const md = memoryMarkdown(mems.data ?? [], pend.data ?? [])
  return (
    <>
      <NavBar
        t="记忆全文"
        s="Markdown"
        right={<PillBtn label="导出" onClick={() => download("记忆.md", md)} />}
      />
      <div className="scroll">
        {mems.isPending ? (
          <Loading />
        ) : (
          <>
            <textarea
              className="md-edit"
              spellCheck={false}
              aria-label="记忆 Markdown 全文"
              value={md}
              readOnly
            />
            <p className="foot">
              记忆按条修改：回到「记忆」，点一条就能编辑或删除。
            </p>
          </>
        )}
      </div>
    </>
  )
}
