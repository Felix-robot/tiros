/* 搜索 (V9 search, 发现 scope): before typing, recent searches and topics; then 综合 · 帖子 · 话题 · 频道 · 用户 ·
   群聊. People, posts and groups come from the search service; channels and topics are matched on this device. */
import {
  keepPreviousData,
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { type ReactNode, useState } from "react"
import {
  CommunitiesService,
  type SearchItem,
  type SearchPage,
  SearchService,
} from "@/client"
import { MEDIA_PX, useMediaUrl } from "../../api/base"
import { useMe } from "../../api/me"
import { Ico } from "../../core/icons"
import {
  Av,
  ErrorBlank,
  Loading,
  SearchField,
  Seg,
  TagChip,
} from "../../core/kit"
import { type Route, useNav } from "../../core/nav"
import { norm } from "../../core/util"
import { useRelationLabel } from "../contacts/people"
import {
  flat,
  K,
  local,
  type Pages,
  rememberSearch,
  useChannels,
  usePost,
  usePostList,
  useProfile,
} from "./api"
import { fmtN, Hl, useDebounced } from "./bits"
import { ChRow } from "./ChannelScreens"
import { MoreRow, PostRow } from "./PostRow"

type Cat = "all" | "posts" | "topics" | "channels" | "people" | "groups"
const CATS: [Cat, string][] = [
  ["all", "综合"],
  ["posts", "帖子"],
  ["topics", "话题"],
  ["channels", "频道"],
  ["people", "用户"],
  ["groups", "群聊"],
]
type ApiCat = "posts" | "people" | "groups"
const API: Record<ApiCat, SearchPage["category"]> = {
  posts: "POSTS",
  people: "PEOPLE",
  groups: "COMMUNITIES",
}
const isApi = (c: Cat): c is ApiCat => c in API

const HASH = /(?<![\p{L}\p{N}_])#([\p{L}\p{N}_]{1,40})/gu

async function search(
  q: string,
  category: SearchPage["category"],
  cursor?: string | null,
) {
  return (
    await SearchService.searchAll({
      query: { q, category, cursor: cursor ?? undefined, limit: 20 },
      throwOnError: true,
    })
  ).data
}

/** topics in the posts this device has loaded: [slug, label as written, posts] */
function useLocalTopics(): [string, string, number][] {
  const qc = useQueryClient()
  usePostList("ch", "")
  const seen = new Map<string, { body: string; topics: string[] }>()
  for (const [, d] of qc.getQueriesData<Pages>({ queryKey: K.lists }))
    for (const p of flat(d)) seen.set(p.id, p)
  const n = new Map<string, number>()
  const label = new Map<string, string>()
  for (const p of seen.values()) {
    for (const t of p.topics) n.set(t, (n.get(t) ?? 0) + 1)
    for (const m of p.body.matchAll(HASH)) {
      const slug = m[1].toLowerCase()
      if (!label.has(slug)) label.set(slug, m[1])
    }
  }
  return [...n.entries()]
    .sort((a, b) => b[1] - a[1])
    .map(([t, k]) => [t, label.get(t) ?? t, k])
}

function TopicRow({
  label,
  q,
  onOpen,
}: {
  label: string
  q?: string
  onOpen: () => void
}) {
  return (
    <button type="button" className="crow compact" onClick={onOpen}>
      <span className="hash">
        <Ico n="hash" />
      </span>
      <div className="mid">
        <div className="nm">
          <b>
            <Hl text={label} q={q} />
          </b>
        </div>
      </div>
    </button>
  )
}

function PersonHit({
  it,
  q,
  onOpen,
}: {
  it: SearchItem
  q: string
  onOpen: () => void
}) {
  const nav = useNav()
  const prof = useProfile(it.handle)
  const src = useMediaUrl(prof.data?.avatar_media_id, MEDIA_PX.avatar)
  const org = prof.data?.institution
  const me = useMe()
  const state = useRelationLabel(me.id, prof.data?.user_id)
  return (
    <button
      type="button"
      className="crow compact"
      onClick={() => {
        onOpen()
        void nav.push({ n: "person", id: it.handle ?? "" })
      }}
    >
      <Av name={it.title} id={prof.data?.user_id ?? it.id} src={src} />
      <div className="mid">
        <div className="nm">
          <b>
            <Hl text={it.title} q={q} />
          </b>
        </div>
        <div className="pv">
          @{it.handle}
          {org ? ` · ${org}` : ""}
        </div>
      </div>
      {state ? <span className="state">{state}</span> : null}
    </button>
  )
}

function GroupHit({
  it,
  q,
  size,
  onOpen,
}: {
  it: SearchItem
  q: string
  size?: number
  onOpen: () => void
}) {
  const nav = useNav()
  return (
    <button
      type="button"
      className="crow compact"
      onClick={() => {
        onOpen()
        void nav.push({ n: "group", id: it.id })
      }}
    >
      <Av name={it.title} id={it.id} />
      <div className="mid">
        <div className="nm">
          <b>
            <Hl text={it.title} q={q} />
          </b>
        </div>
        <div className="pv">
          群聊{size != null ? ` · ${fmtN(size)} 位成员` : ""}
        </div>
      </div>
    </button>
  )
}

function PostHit({ id }: { id: string }) {
  const qc = useQueryClient()
  const p = usePost(id, qc)
  return p.data ? <PostRow p={p.data} /> : null
}

function Results({
  q,
  cat,
  setCat,
  onOpen,
}: {
  q: string
  cat: Cat
  setCat: (c: Cat) => void
  onOpen: () => void
}) {
  const nav = useNav()
  const api = q.length >= 2
  const all = useQuery({
    queryKey: K.search("ALL", q),
    enabled: api && !isApi(cat),
    staleTime: 30_000,
    placeholderData: keepPreviousData,
    queryFn: () => search(q, "ALL"),
  })
  const one = useInfiniteQuery({
    queryKey: K.search(cat, q),
    enabled: api && isApi(cat),
    staleTime: 30_000,
    placeholderData: keepPreviousData,
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) => search(q, API[cat as ApiCat], pageParam),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  })
  const groupsQ = useQuery({
    queryKey: ["tiros", "feed", "my-groups"],
    enabled: api,
    staleTime: 60_000,
    queryFn: async () =>
      (await CommunitiesService.getCommunities({ throwOnError: true })).data,
  })
  const chs = useChannels()
  const localTopics = useLocalTopics()
  const src = isApi(cat) ? one : all
  const items: SearchItem[] = isApi(cat)
    ? (one.data?.pages.flatMap((p) => p.items) ?? [])
    : (all.data?.items ?? [])
  const nq = norm(q)
  const people = items.filter((i) => i.kind === "PEOPLE" && i.handle)
  const groups = items.filter((i) => i.kind === "COMMUNITIES")
  const posts = items.filter((i) => i.kind === "POSTS")
  const chans = (chs.data ?? []).filter((c) =>
    norm(c.name + c.description + c.slug).includes(nq),
  )
  const topics = new Map<string, string>()
  for (const [slug, label] of localTopics)
    if (norm(label).includes(nq)) topics.set(slug, label)
  for (const it of posts)
    for (const m of `${it.title} ${it.excerpt}`.matchAll(HASH)) {
      const slug = m[1].toLowerCase()
      if (norm(m[1]).includes(nq) && !topics.has(slug)) topics.set(slug, m[1])
    }
  const size = (id: string) =>
    groupsQ.data?.find((g) => g.id === id)?.member_count

  const head = (
    <Seg items={CATS} active={cat} onChange={setCat} id="fscat-seg" />
  )
  if (api && src.isPending && !src.data)
    return (
      <>
        {head}
        <Loading skel={false} label="正在搜索" />
      </>
    )
  if (api && src.isError && !src.data)
    return (
      <>
        {head}
        <ErrorBlank error={src.error} retry={() => void src.refetch()} />
      </>
    )

  const lim = cat === "all"
  /* in 综合 each kind shows three, with 全部 to see the rest (the service gives at most ten of each) */
  const sec = (k: Cat, title: string, rows: ReactNode[], capped = false) =>
    rows.length && (lim || cat === k) ? (
      <>
        {lim ? (
          <div className="sec-title">
            <span>{title}</span>
            {rows.length > 3 ? (
              <button type="button" onClick={() => setCat(k)}>
                {capped && rows.length >= 10 ? "全部" : `全部 ${rows.length}`}
              </button>
            ) : null}
          </div>
        ) : null}
        <div className="list plain">{lim ? rows.slice(0, 3) : rows}</div>
      </>
    ) : null

  const peopleRows = people.map((it) => (
    <PersonHit key={it.id} it={it} q={q} onOpen={onOpen} />
  ))
  const groupRows = groups.map((it) => (
    <GroupHit key={it.id} it={it} q={q} size={size(it.id)} onOpen={onOpen} />
  ))
  const chanRows = chans.map((c) => <ChRow key={c.id} c={c} q={q} join />)
  const topicRows = [...topics].map(([slug, label]) => (
    <TopicRow
      key={slug}
      label={label}
      q={q}
      onOpen={() => {
        onOpen()
        void nav.push({ n: "topic", id: slug })
      }}
    />
  ))
  const showPosts = posts.length > 0 && (lim || cat === "posts")
  const nothing =
    (lim || cat === "people") && peopleRows.length
      ? false
      : (lim || cat === "groups") && groupRows.length
        ? false
        : (lim || cat === "channels") && chanRows.length
          ? false
          : (lim || cat === "topics") && topicRows.length
            ? false
            : !showPosts
  return (
    <>
      {head}
      {nothing ? (
        <div className="blank">
          <b>没有找到「{q}」</b>
          {!api && (lim || isApi(cat))
            ? "再多输入一个字，就能搜索用户、群聊和帖子。"
            : null}
        </div>
      ) : (
        <>
          {sec("people", "用户", peopleRows, true)}
          {sec("groups", "群聊", groupRows, true)}
          {sec("channels", "频道", chanRows)}
          {sec("topics", "话题", topicRows)}
          {showPosts ? (
            <>
              {lim ? (
                <div className="sec-title">
                  <span>帖子</span>
                </div>
              ) : null}
              <div className="srch-posts" onClickCapture={onOpen}>
                {posts.map((it) => (
                  <PostHit key={it.id} id={it.id} />
                ))}
              </div>
            </>
          ) : null}
          {isApi(cat) ? <MoreRow q={one} /> : null}
        </>
      )}
    </>
  )
}

function Idle({
  recent,
  use,
  clear,
}: {
  recent: string[]
  use: (q: string) => void
  clear: () => void
}) {
  const nav = useNav()
  const topics = useLocalTopics().slice(0, 6)
  return (
    <>
      {recent.length ? (
        <>
          <div className="sec-title">
            <span>最近搜索</span>
            <button type="button" onClick={clear}>
              清除
            </button>
          </div>
          <div className="recent">
            {recent.map((t) => (
              <TagChip key={t} label={t} onClick={() => use(t)} />
            ))}
          </div>
        </>
      ) : null}
      {topics.length ? (
        <>
          <div className="sec-title">
            <span>话题</span>
          </div>
          <div className="list plain">
            {topics.map(([slug, label]) => (
              <TopicRow
                key={slug}
                label={label}
                onOpen={() => void nav.push({ n: "topic", id: slug })}
              />
            ))}
          </div>
        </>
      ) : null}
    </>
  )
}

export function SearchScreen({ r }: { r: Route }) {
  const nav = useNav()
  const [q, setQ] = useState(() => String(r.p?.q ?? ""))
  const [cat, setCat] = useState<Cat>("all")
  const [recent, setRecent] = useState(() => local.get<string[]>("recent", []))
  const dq = useDebounced(q.trim(), 250)
  const term = q.trim() ? dq : ""
  const remember = () => {
    rememberSearch(q)
    setRecent(local.get<string[]>("recent", []))
  }
  return (
    <div
      className="scroll srch"
      style={{ paddingTop: "calc(var(--ti) + 8px)" }}
    >
      <div className="search-wrap">
        <SearchField
          value={q}
          onChange={setQ}
          placeholder="搜索帖子、话题和频道"
          label="搜索"
          autoFocus
          onSubmit={remember}
        />
        <button type="button" className="cancel" onClick={() => void nav.pop()}>
          取消
        </button>
      </div>
      <div className="sres">
        {term ? (
          <Results q={term} cat={cat} setCat={setCat} onOpen={remember} />
        ) : (
          <Idle
            recent={recent}
            use={setQ}
            clear={() => {
              local.set("recent", null)
              setRecent([])
            }}
          />
        )}
      </div>
    </div>
  )
}
