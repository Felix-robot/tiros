/* 频道 (V9 channels): search first, the joined channels one level down, the rest by category; 已加入的频道
   (chjoined) with a membership control per channel; one channel's page with its posts (channel). */
import { type QueryClient, useQueryClient } from "@tanstack/react-query"
import { type ReactNode, useState } from "react"
import type { ChannelPublic } from "@/client"
import { Ico } from "../../core/icons"
import { Blank, ErrorBlank, Loading, NavBar, SearchField } from "../../core/kit"
import { openMenu, toast } from "../../core/layers"
import { type Route, useNav } from "../../core/nav"
import { norm } from "../../core/util"
import {
  type Ch,
  chGlyph,
  joinedInOrder,
  openCompose,
  setJoined,
  useChannels,
  usePostList,
} from "./api"
import { fmtN, Hl } from "./bits"
import { PostList } from "./PostRow"

async function join(qc: QueryClient, c: ChannelPublic) {
  if (await setJoined(qc, c, true)) toast(`已加入「${c.name}」`)
}

function openLeave(el: HTMLElement, c: ChannelPublic, qc: QueryClient) {
  openMenu(
    el,
    [
      {
        icon: "close",
        label: "退出频道",
        danger: true,
        onClick: async () => {
          if (await setJoined(qc, c, false)) toast("已退出")
        },
      },
    ],
    { label: c.name },
  )
}

export function ChRow({
  c,
  q,
  intro,
  join: canJoin,
  manage,
}: {
  c: ChannelPublic
  q?: string
  intro?: boolean
  join?: boolean
  manage?: boolean
}) {
  const nav = useNav()
  const qc = useQueryClient()
  return (
    <div className="ch-row" data-ch={c.id}>
      <button
        type="button"
        className="pcell"
        onClick={() => void nav.push({ n: "channel", id: c.id })}
      >
        <span className="chg" aria-hidden="true">
          {chGlyph(c.name)}
        </span>
        <span className="nm">
          <b>
            <Hl text={c.name} q={q} />
          </b>
          <small>
            {fmtN(c.member_count)} 位成员
            {intro && c.description ? ` · ${c.description}` : ""}
          </small>
        </span>
      </button>
      {manage ? (
        <button
          type="button"
          className="btn line sm ch-joined"
          aria-haspopup="menu"
          onClick={(e) => openLeave(e.currentTarget, c, qc)}
        >
          已加入
          <Ico n="down" />
        </button>
      ) : canJoin ? (
        c.joined ? (
          <span className="state">已加入</span>
        ) : (
          <button
            type="button"
            className="btn tinted sm"
            onClick={() => void join(qc, c)}
          >
            加入
          </button>
        )
      ) : null}
    </div>
  )
}

export function ChannelsScreen() {
  const nav = useNav()
  const chs = useChannels()
  const [q, setQ] = useState("")
  const list = chs.data ?? []
  const nq = norm(q)
  let body: ReactNode
  if (chs.isPending) body = <Loading />
  else if (chs.isError)
    body = <ErrorBlank error={chs.error} retry={() => void chs.refetch()} />
  else if (nq) {
    const hits = list.filter((c) =>
      norm(c.name + c.description + c.slug).includes(nq),
    )
    body = hits.length ? (
      <div className="list plain">
        {hits.map((c) => (
          <ChRow key={c.id} c={c} q={q.trim()} intro join />
        ))}
      </div>
    ) : (
      <div className="blank">没有找到「{q.trim()}」</div>
    )
  } else {
    const rec = list
      .filter((c) => !c.joined)
      .sort((a, b) => b.member_count - a.member_count)
    const cats = [...new Set(rec.map((c) => c.category || "其他"))]
    body = (
      <>
        <div className="glist">
          <button
            type="button"
            className="row press"
            onClick={() => void nav.push({ n: "chjoined" })}
          >
            <span className="tx">
              <b>已加入的频道</b>
            </span>
            <span className="trail">
              <span>{list.filter((c) => c.joined).length}</span>
              <Ico n="chev" c="chev" />
            </span>
          </button>
        </div>
        {rec.length ? (
          cats.map((cat) => (
            <div key={cat}>
              <div className="cap">{cats.length > 1 ? cat : "推荐频道"}</div>
              <div className="list plain">
                {rec
                  .filter((c) => (c.category || "其他") === cat)
                  .map((c) => (
                    <ChRow key={c.id} c={c} intro join />
                  ))}
              </div>
            </div>
          ))
        ) : (
          <>
            <div className="cap">推荐频道</div>
            <div className="blank">你已经加入了全部频道</div>
          </>
        )}
      </>
    )
  }
  return (
    <>
      <NavBar t="频道" />
      <div className="scroll chs-scroll">
        <SearchField value={q} onChange={setQ} placeholder="搜索频道" />
        {body}
      </div>
    </>
  )
}

export function ChJoinedScreen() {
  const nav = useNav()
  const chs = useChannels()
  const list = joinedInOrder(chs.data)
  return (
    <>
      <NavBar t="已加入的频道" s={list.length ? `${list.length} 个` : ""} />
      <div className="scroll">
        {chs.isPending ? (
          <Loading />
        ) : chs.isError ? (
          <ErrorBlank error={chs.error} retry={() => void chs.refetch()} />
        ) : list.length ? (
          <>
            <div className="list plain">
              {list.map((c) => (
                <ChRow key={c.id} c={c} manage />
              ))}
            </div>
            <p className="foot">发现页顶部按这里的顺序显示。</p>
          </>
        ) : (
          <div className="blank">
            <b>还没有加入频道</b>
            <button
              type="button"
              className="link"
              onClick={() =>
                nav.stack.length > 1 &&
                nav.stack[nav.stack.length - 2]?.n === "channels"
                  ? void nav.pop()
                  : void nav.push({ n: "channels" })
              }
            >
              去看看推荐
            </button>
          </div>
        )}
      </div>
    </>
  )
}

export function ChannelScreen({ r }: { r: Route }) {
  const nav = useNav()
  const qc = useQueryClient()
  const chs = useChannels()
  const c = chs.data?.find((x) => x.id === r.id) as Ch | undefined
  const q = usePostList("ch", r.id ?? "", !!r.id)
  if (!c)
    return (
      <>
        <NavBar t="频道" />
        <div className="scroll">
          {chs.isPending ? (
            <Loading />
          ) : chs.isError ? (
            <ErrorBlank error={chs.error} retry={() => void chs.refetch()} />
          ) : (
            <Blank title="频道不存在">这个频道可能已经停用。</Blank>
          )}
        </div>
      </>
    )
  return (
    <>
      <NavBar t={c.name} />
      <div className="scroll ch-scroll">
        <header className="ch-head">
          <span className="chg lg" aria-hidden="true">
            {chGlyph(c.name)}
          </span>
          <div className="ch-id">
            <h1>{c.name}</h1>
            <p>
              {c.community_id ? (
                <span className="ch-org">
                  社群 · {c.community_name || "群聊"}
                </span>
              ) : null}
              {fmtN(c.member_count)} 位成员
            </p>
          </div>
          {c.joined ? (
            <button
              type="button"
              className="btn line sm"
              aria-haspopup="menu"
              onClick={(e) => openLeave(e.currentTarget, c, qc)}
            >
              已加入
              <Ico n="down" />
            </button>
          ) : (
            <button
              type="button"
              className="btn primary sm"
              onClick={() => void join(qc, c)}
            >
              加入
            </button>
          )}
        </header>
        {c.description ? <p className="ch-intro">{c.description}</p> : null}
        <div className="ch-list">
          <PostList
            q={q}
            inChannel={c.id}
            mod={c.can_manage ? c : undefined}
            empty={
              <div className="blank">
                <b>还没有帖子</b>
              </div>
            }
          />
        </div>
      </div>
      {c.joined ? (
        <button
          type="button"
          className="fab"
          aria-label={`在${c.name}发帖`}
          onClick={() => openCompose(nav, c.id)}
        >
          <Ico n="plus" />
        </button>
      ) : null}
    </>
  )
}
