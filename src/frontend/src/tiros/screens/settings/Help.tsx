/* 帮助中心 (V9 help · helpcat · helpart): home with search (V9 helpsearch is merged in), category, article.
   The help home opens from the drawer, so it closes like a root page; the header's search and menu circles work on
   every help page. */
import { type ReactNode, useEffect, useRef, useState } from "react"
import { useMe } from "../../api/me"
import { Ico } from "../../core/icons"
import { Circle, Hdr, NRow, SearchField, TitlePill } from "../../core/kit"
import { openMenu } from "../../core/layers"
import { type Route, useNav } from "../../core/nav"
import { norm } from "../../core/util"
import { hlt } from "../contacts/Contacts"
import { useReplayGuide } from "../tiros/guide"
import { usePublicConfig } from "./accountApi"
import {
  bodyText,
  HELP,
  HELP_RECS,
  HELP_TOP,
  helpArt,
  helpCat,
} from "./helpContent"
import "./settings.css"

/* line pictures in the app's drawing style (V9 helpPic): ink strokes, one accent shape */
const PICS: Record<string, ReactNode> = {
  use: (
    <>
      <rect x="56" y="6" width="48" height="74" rx="9" />
      <path d="M66 64h28" />
      <circle cx="68" cy="72" r="2" />
      <circle cx="77" cy="72" r="2" />
      <circle cx="86" cy="72" r="2" />
      <circle cx="95" cy="72" r="2" />
      <rect x="64" y="16" width="32" height="10" rx="5" className="acc" />
      <path d="M64 34h32M64 42h22M64 50h27" />
      <path d="M18 30h26M24 40h20M112 26h30M112 36h22" />
    </>
  ),
  groups: (
    <>
      <rect x="30" y="10" width="100" height="64" rx="10" />
      <circle cx="62" cy="32" r="8" />
      <circle cx="98" cy="32" r="8" />
      <circle cx="80" cy="28" r="9" className="acc" />
      <path d="M50 52a12 12 0 0 1 24 0M86 52a12 12 0 0 1 24 0" />
      <path
        d="M46 64h8M58 64h8M70 64h8M82 64h8M94 64h8M106 64h8"
        className="acc"
      />
      <path d="M10 30h12M138 48h14" />
    </>
  ),
  pa: (
    <>
      <circle cx="80" cy="34" r="20" />
      <path
        className="acc"
        d="M80 22c.9 6.4 3.3 9 9.6 9.9-6.3.9-8.7 3.5-9.6 9.9-.9-6.4-3.3-9-9.6-9.9 6.3-.9 8.7-3.5 9.6-9.9Z"
      />
      <rect x="16" y="56" width="52" height="16" rx="8" />
      <rect x="92" y="62" width="52" height="16" rx="8" />
      <path d="M24 64h32M100 70h30" />
    </>
  ),
  account: (
    <>
      <rect x="34" y="14" width="92" height="58" rx="8" />
      <circle cx="58" cy="38" r="9" />
      <path d="M45 60a13 13 0 0 1 26 0" />
      <path d="M82 32h30M82 42h22M82 52h26" />
      <rect x="104" y="6" width="26" height="26" rx="4" className="acc" />
    </>
  ),
  safety: (
    <>
      <path d="M80 8 108 18v20c0 16-13 28-28 36-15-8-28-20-28-36V18z" />
      <rect className="acc" x="70" y="34" width="20" height="16" rx="3" />
      <path d="M74 34v-4a6 6 0 0 1 12 0v4" />
      <path d="M18 22h22M120 60h24" />
    </>
  ),
  rules: (
    <>
      <rect x="50" y="6" width="60" height="74" rx="6" />
      <path d="M62 22l4 4 7-8M62 40l4 4 7-8M62 58l4 4 7-8" />
      <path d="M80 23h18M80 41h18M80 59h12" />
      <circle className="acc" cx="122" cy="20" r="8" />
    </>
  ),
}

function HelpPic({ k, big }: { k: string; big?: boolean }) {
  return (
    <svg
      className="h-pic"
      viewBox="0 0 160 84"
      width={big ? 320 : 132}
      height={big ? 168 : 84}
      fill="none"
      stroke="currentColor"
      strokeWidth={1.4}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {PICS[k] ?? PICS.use}
    </svg>
  )
}

/* the search text survives going into an article and back (V9 helpq); a search tap elsewhere focuses it on return */
let helpQ = ""
let focusSearch = false

function useHelpNav() {
  const nav = useNav()
  const toHome = () => {
    const i = nav.stack.map((r) => r.n).lastIndexOf("help")
    if (i >= 0 && i < nav.stack.length - 1)
      void nav.pop(nav.stack.length - 1 - i)
    else if (i < 0) void nav.push({ n: "help" })
  }
  return {
    nav,
    toHome,
    search: () => {
      focusSearch = true
      toHome()
    },
    menu: (el: HTMLButtonElement) =>
      openMenu(
        el,
        [
          { icon: "help", label: "帮助中心首页", onClick: toHome },
          "sep",
          ...HELP.map((c) => ({
            icon: "file" as const,
            label: c.t,
            onClick: () => void nav.push({ n: "helpcat", id: c.id }),
          })),
        ],
        { label: "帮助分类" },
      ),
  }
}

function HelpHdr({
  t,
  root,
  onSearch,
}: {
  t: string
  root?: boolean
  onSearch?: () => void
}) {
  const h = useHelpNav()
  return (
    <Hdr
      cls="help-hd"
      l={
        <Circle
          icon={root ? "close" : "back"}
          label={root ? "关闭" : "返回"}
          onClick={() => void h.nav.pop()}
        />
      }
      c={<TitlePill t={t} />}
      r={
        <div className="hdr-side r">
          <Circle
            icon="search"
            label="搜索帮助"
            onClick={onSearch ?? h.search}
          />
          <Circle icon="menu" label="帮助分类" menu onClick={h.menu} />
        </div>
      }
    />
  )
}

function ArtRow({
  cid,
  aid,
  n,
  q,
}: {
  cid: string
  aid: string
  n?: number
  q?: string
}) {
  const nav = useNav()
  const c = helpCat(cid)
  const a = helpArt(cid, aid)
  if (!c || !a) return null
  return (
    <li>
      <button
        type="button"
        className="press"
        onClick={() => void nav.push({ n: "helpart", id: `${cid}|${aid}` })}
      >
        <span className="h-n">
          {n ? String(n).padStart(2, "0") : <Ico n="file" />}
        </span>
        {q !== undefined ? (
          <span className="h-hit">
            <span>{hlt(a[1], q)}</span>
            <small>{c.t}</small>
          </span>
        ) : (
          <span>{a[1]}</span>
        )}
      </button>
    </li>
  )
}

function focusIn(box: HTMLElement | null) {
  const input = box?.querySelector("input")
  if (!input) return
  input.scrollIntoView({ block: "center" })
  input.focus({ preventScroll: true })
}

export function HelpScreen() {
  const me = useMe()
  const replay = useReplayGuide()
  const nav = useNav()
  const cfg = usePublicConfig().data ?? null
  const [q, setQ] = useState(helpQ)
  const field = useRef<HTMLDivElement>(null)
  const focus = () => focusIn(field.current)
  useEffect(() => {
    if (!focusSearch) return
    focusSearch = false
    const t = window.setTimeout(() => focusIn(field.current), 320)
    return () => window.clearTimeout(t)
  }, [])
  const change = (v: string) => {
    helpQ = v
    setQ(v)
  }
  const nq = norm(q)
  const hits = nq
    ? HELP.flatMap((c) =>
        c.arts
          .filter((a) => norm(a[1] + bodyText(a[2], cfg)).includes(nq))
          .map((a) => [c.id, a[0]] as const),
      )
    : []
  return (
    <>
      <HelpHdr t="帮助中心" root onSearch={focus} />
      <div className="scroll help-scroll">
        <h1 className="h-greet">
          你好，{me.name}
          <br />
          <span>有什么可以帮助你？</span>
        </h1>
        <div ref={field}>
          <SearchField value={q} onChange={change} placeholder="搜索帮助文章" />
        </div>
        {nq ? (
          hits.length ? (
            <ol className="h-list">
              {hits.map(([c, a]) => (
                <ArtRow key={`${c}|${a}`} cid={c} aid={a} q={q.trim()} />
              ))}
            </ol>
          ) : (
            <div className="blank h-empty">
              没有找到「{q.trim()}」相关的文章
            </div>
          )
        ) : null}
        <div className="h-cats">
          {HELP.map((c) => (
            <button
              type="button"
              key={c.id}
              className="h-cat press"
              onClick={() => void nav.push({ n: "helpcat", id: c.id })}
            >
              <HelpPic k={c.id} />
              <b>{c.t}</b>
              <small>{c.intro}</small>
            </button>
          ))}
        </div>
        <div className="cap">常见问题</div>
        <ol className="h-list">
          {HELP_TOP.map(([c, a], i) => (
            <ArtRow key={`${c}|${a}`} cid={c} aid={a} n={i + 1} />
          ))}
        </ol>
        <div className="cap">推荐文章</div>
        <div className="h-recs">
          {HELP_RECS.map(([c, a]) => (
            <button
              type="button"
              key={`${c}|${a}`}
              className="h-rec press"
              onClick={() => void nav.push({ n: "helpart", id: `${c}|${a}` })}
            >
              <small>{helpCat(c)?.t}</small>
              <b>{helpArt(c, a)?.[1]}</b>
            </button>
          ))}
        </div>
        <div className="glist h-guide">
          <NRow icon="compass" t="重新查看新手引导" onClick={replay} />
        </div>
      </div>
    </>
  )
}

export function HelpCatScreen({ r }: { r: Route }) {
  const nav = useNav()
  const c = helpCat(String(r.id ?? ""))
  if (!c)
    return (
      <>
        <HelpHdr t="帮助中心" />
        <div className="scroll help-scroll">
          <div className="blank">没有这个分类</div>
        </div>
      </>
    )
  const all = !!r.p?.all || c.arts.length <= 4
  const arts = all ? c.arts : c.arts.slice(0, 4)
  return (
    <>
      <HelpHdr t={r.p?.all ? c.t : "帮助中心"} />
      <div className="scroll help-scroll">
        {r.p?.all ? null : (
          <section className="h-hero">
            <h1>{c.t}</h1>
            <p>{c.intro}</p>
            <div className="h-art">
              <HelpPic k={c.id} big />
            </div>
            {c.arts.length > 4 ? (
              <button
                type="button"
                className="btn primary sm"
                onClick={() =>
                  void nav.push({ n: "helpcat", id: c.id, p: { all: 1 } })
                }
              >
                查看全部文章
              </button>
            ) : null}
          </section>
        )}
        <ol className="h-list">
          {arts.map((a, i) => (
            <ArtRow key={a[0]} cid={c.id} aid={a[0]} n={i + 1} />
          ))}
        </ol>
      </div>
    </>
  )
}

export function HelpArtScreen({ r }: { r: Route }) {
  const cfg = usePublicConfig().data ?? null
  const [cid, aid] = String(r.id ?? "").split("|")
  const c = helpCat(cid)
  const a = helpArt(cid, aid)
  if (!c || !a)
    return (
      <>
        <HelpHdr t="帮助中心" />
        <div className="scroll help-scroll">
          <div className="blank">这篇文章不存在</div>
        </div>
      </>
    )
  const others = c.arts.filter((x) => x !== a)
  return (
    <>
      <HelpHdr t={c.t} />
      <div className="scroll help-scroll">
        <article className="h-article">
          <small>{c.t}</small>
          <h1>{a[1]}</h1>
          {bodyText(a[2], cfg)
            .split("\n")
            .map((p) => (
              <p key={p}>{p}</p>
            ))}
        </article>
        {others.length ? (
          <>
            <div className="cap">同类文章</div>
            <ol className="h-list">
              {others.map((x) => (
                <ArtRow key={x[0]} cid={c.id} aid={x[0]} />
              ))}
            </ol>
          </>
        ) : null}
      </div>
    </>
  )
}
