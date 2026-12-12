/* The Personal Agent page (V9 agent: the bot, its name, 人设 and 记忆 as two private cards) with the two
   preference switches, and 编辑形象 (V9 botedit: shape, colour, material, hat over a live preview). */
import { useQueryClient } from "@tanstack/react-query"
import { type ReactNode, useEffect, useState } from "react"
import {
  AgentAv,
  AgentBot,
  BOT_COLORS,
  BOT_HATS,
  BOT_MATERIALS,
  BOT_SHAPES,
  type BotLook,
} from "../../core/bot"
import { Ico, type IconName } from "../../core/icons"
import {
  Circle,
  errorText,
  Hdr,
  Ph,
  PillBtn,
  Seg,
  TitlePill,
  TRow,
} from "../../core/kit"
import { openAlert, openMenu, openPrompt, toast } from "../../core/layers"
import { useNav } from "../../core/nav"
import { DAY, startOfDay, toMs } from "../../core/util"
import {
  agentErrorText,
  savePreference,
  useMemories,
  usePreference,
} from "./data"
import {
  NAME_MAX,
  saveAgentLook,
  saveAgentName,
  useAgentIdentity,
} from "./look"

/** 今天更新 / 昨天更新 / 前天更新, otherwise the date */
function updLabel(at: string | null | undefined) {
  const t = toMs(at)
  if (!t) return ""
  const d = Math.round((startOfDay(Date.now()) - startOfDay(t)) / DAY)
  if (d <= 0) return "今天更新"
  if (d === 1) return "昨天更新"
  if (d === 2) return "前天更新"
  const x = new Date(t)
  return `${x.getFullYear() === new Date().getFullYear() ? `${x.getMonth() + 1}月${x.getDate()}日` : `${x.getFullYear()}/${x.getMonth() + 1}/${x.getDate()}`}更新`
}

function AgCard({
  icon,
  title,
  upd,
  onClick,
}: {
  icon: IconName
  title: string
  upd: string
  onClick: () => void
}) {
  return (
    <button type="button" className="ag-card press" onClick={onClick}>
      <span className="ag-ic">
        <Ico n={icon} />
      </span>
      <span className="ag-lock" role="img" aria-label="仅你可见">
        <Ico n="lock" />
      </span>
      <b>{title}</b>
      <small className="caution">请谨慎访问</small>
      <span className="ag-meta">{upd}</span>
    </button>
  )
}

type Flag = "use_memory" | "use_public_tags"

export function AgentScreen() {
  const nav = useNav()
  const qc = useQueryClient()
  const agent = useAgentIdentity()
  const pref = usePreference()
  const mems = useMemories()
  const [over, setOver] = useState<Partial<Record<Flag, boolean>>>({})

  const editName = async () => {
    const v = await openPrompt({
      title: "编辑名称",
      value: agent.name,
      max: NAME_MAX,
      hint: "只改变你的 Tiro 的名字",
      validate: (s) => (s ? null : "名称不能为空"),
    })
    if (v == null || v === agent.name) return
    try {
      await saveAgentName(qc, v)
    } catch (e) {
      toast(errorText(e))
    }
  }
  const toggle = async (k: Flag, v: boolean) => {
    setOver((o) => ({ ...o, [k]: v }))
    try {
      await savePreference(qc, { [k]: v })
    } catch (e) {
      toast(agentErrorText(e))
    } finally {
      setOver((o) =>
        Object.fromEntries(Object.entries(o).filter(([x]) => x !== k)),
      )
    }
  }
  const flag = (k: Flag) => over[k] ?? pref.data?.[k] ?? true
  const memUpd = mems.data?.reduce<string | null>(
    (a, m) => (!a || toMs(m.created_at) > toMs(a) ? m.created_at : a),
    null,
  )

  return (
    <>
      <div className="scroll ag-scroll">
        <div className="ag-hero">
          <div className="av-edit">
            <AgentAv
              look={agent.look}
              size={132}
              cls="xl"
              live
              name={agent.name}
            />
            <button
              type="button"
              className="pencil glass"
              aria-label={`编辑 ${agent.name} 的形象和名称`}
              aria-haspopup="menu"
              onClick={(e) =>
                openMenu(
                  e.currentTarget,
                  [
                    {
                      icon: "persona",
                      label: "编辑形象",
                      onClick: () => void nav.push({ n: "botedit" }),
                    },
                    {
                      icon: "edit",
                      label: "编辑名称",
                      onClick: () => void editName(),
                    },
                  ],
                  { label: `编辑 ${agent.name}` },
                )
              }
            >
              <Ico n="edit" />
            </button>
          </div>
          <h1>{agent.name}</h1>
          <p className="sub">你的 Tiro</p>
        </div>
        <div className="ag-cards">
          <AgCard
            icon="persona"
            title="人设"
            upd={updLabel(pref.data?.updated_at)}
            onClick={() => void nav.push({ n: "role" })}
          />
          <AgCard
            icon="brain"
            title="记忆"
            upd={updLabel(memUpd)}
            onClick={() => void nav.push({ n: "memory" })}
          />
        </div>
        <div className="cap">找人和回复时</div>
        <div className="glist ag-prefs">
          <TRow
            t="参考记忆"
            sub="只用你确认过的记忆"
            on={flag("use_memory")}
            disabled={!pref.data}
            onChange={(v) => void toggle("use_memory", v)}
          />
          <TRow
            t="参考公开标签"
            sub="只看主页上公开的标签"
            on={flag("use_public_tags")}
            disabled={!pref.data}
            onChange={(v) => void toggle("use_public_tags", v)}
          />
        </div>
        <p className="foot">
          {agent.name} 的回复和推荐由 AI 生成，可能有误，请注意核实。
        </p>
      </div>
      <Hdr
        l={<Circle icon="back" label="返回" onClick={() => void nav.pop()} />}
        c={<span style={{ flex: 1 }} />}
        r={<Ph />}
        cls="clear"
      />
    </>
  )
}

/* ---------------- 编辑形象 ---------------- */
type BeTab = "shape" | "color" | "material" | "wear"
const BE_TABS: [BeTab, string][] = [
  ["shape", "形状"],
  ["color", "颜色"],
  ["material", "材质"],
  ["wear", "配饰"],
]

export function BotEditScreen() {
  const nav = useNav()
  const qc = useQueryClient()
  const agent = useAgentIdentity()
  const [draft, setDraft] = useState<BotLook>(agent.look)
  const [touched, setTouched] = useState(false)
  const [tab, setTab] = useState<BeTab>("shape")
  const savedKey = JSON.stringify(agent.look)
  const dirty = JSON.stringify(draft) !== savedKey
  /* the preference may arrive after the page opened: follow it until the user picks something */
  useEffect(() => {
    if (!touched) setDraft(JSON.parse(savedKey) as BotLook)
  }, [savedKey, touched])
  const set = (k: keyof BotLook, v: string) => {
    setTouched(true)
    setDraft((d) => (d[k] === v ? d : { ...d, [k]: v }))
  }

  const back = () => {
    if (!dirty) {
      void nav.pop()
      return
    }
    openAlert("放弃对形象的修改？", "返回后，这次的修改不会保存。", [
      { label: "继续编辑" },
      { label: "放弃修改", style: "danger", onClick: () => void nav.pop() },
    ])
  }
  const done = async () => {
    try {
      if (dirty) await saveAgentLook(qc, draft)
    } catch (e) {
      toast(errorText(e))
      return
    }
    void nav.pop()
  }

  const opt = (
    k: keyof BotLook,
    v: string,
    label: string,
    inner: ReactNode,
    cls = "",
  ) => (
    // biome-ignore lint/a11y/useSemanticElements: V9 option tiles are buttons with radio semantics inside a radiogroup
    <button
      type="button"
      key={v}
      className={`be-opt press ${cls} ${draft[k] === v ? "on" : ""}`}
      role="radio"
      aria-checked={draft[k] === v}
      aria-label={label}
      onClick={() => set(k, v)}
    >
      {inner}
      <span className="be-l">{label}</span>
    </button>
  )
  const tile = (look: BotLook, size: number) => (
    <AgentBot look={look} size={size} turn={0} seed={0.3} state="default" />
  )

  let grid: ReactNode
  if (tab === "shape")
    grid = (
      <div className="be-grid" role="radiogroup" aria-label="形状">
        {BOT_SHAPES.map(([k, l]) =>
          opt("shape", k, l, tile({ ...draft, shape: k }, 52)),
        )}
      </div>
    )
  else if (tab === "color")
    grid = (
      <div className="be-grid" role="radiogroup" aria-label="颜色">
        {BOT_COLORS.map(([k, l, c]) =>
          opt(
            "color",
            k,
            l,
            <span className="be-sw" style={{ ["--sw" as string]: c }} />,
            "col",
          ),
        )}
      </div>
    )
  else if (tab === "material")
    grid = (
      <div className="be-grid" role="radiogroup" aria-label="材质">
        {BOT_MATERIALS.map(([k, l], i) =>
          opt(
            "material",
            k,
            l,
            tile({ ...draft, material: k }, i ? 52 : 72),
            i ? "" : "w2",
          ),
        )}
      </div>
    )
  else
    grid = (
      <>
        <div className="be-slot">
          <span className="be-cat">
            <Ico n="tophat" />
            头饰
          </span>
        </div>
        <div className="be-grid" role="radiogroup" aria-label="头饰">
          {BOT_HATS.map(([k, l]) =>
            opt(
              "hat",
              k,
              l,
              k === "none" ? (
                <span className="be-none">
                  <Ico n="block" />
                </span>
              ) : (
                tile({ ...draft, hat: k }, 56)
              ),
              k === "none" ? "" : "w2",
            ),
          )}
        </div>
      </>
    )

  return (
    <>
      <Hdr
        l={<Circle icon="back" label="返回" onClick={back} />}
        c={<TitlePill t="编辑形象" />}
        r={<PillBtn label="完成" cls="be-done" onClick={() => void done()} />}
      />
      <div className="be-stage">
        <span className="be-floor" aria-hidden="true" />
        <AgentBot
          look={draft}
          size={176}
          interactive
          label="形象预览"
          cls="be-prev"
        />
      </div>
      <div className="be-panel">
        <Seg items={BE_TABS} active={tab} onChange={setTab} id="be-seg" />
        <div className="be-body" key={tab}>
          {grid}
        </div>
      </div>
    </>
  )
}
