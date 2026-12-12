/* 一键找人: the people a find-people message found, right under the reply (content_json.type "people_search").
   Each person: avatar, name, school (自填) and headline, why they match, 看主页 and 关注 / 回关 (私信 once you
   follow each other: 联系人 = 互相关注). Publishing the need is the optional next step: it sends
   「把需求发出去：…」, which goes through the usual draft and 确认发布. */
import { useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import type { AgentSessionPublic } from "@/client"
import { useFollowSummary, useMe } from "../../api/me"
import { Ico } from "../../core/icons"
import { toast } from "../../core/layers"
import { useNav } from "../../core/nav"
import { FollowBtn } from "../contacts/Follows"
import { errText, openMutualDm, useContactPeople } from "../contacts/people"
import { Inst, PersonAv, type PersonBits, personRoute } from "./person"
import { send } from "./runs"

export interface FoundPerson {
  user_id: string
  name: string
  handle: string | null
  avatar_media_id: string | null
  headline: string | null
  institution: string | null
  reasons: string[]
}

export interface FoundPost {
  post_id: string
  author_id: string
  author_name: string
  author_handle: string | null
  author_avatar_media_id: string | null
  snippet: string
  seeking?: string[]
  offering?: string[]
  summary?: string
  reasons?: string[]
}

export interface PeopleSearchCard {
  type: "people_search"
  query: string
  terms: string[]
  count: number
  candidates: FoundPerson[]
  posts?: FoundPost[]
}

const bits = (p: FoundPerson): PersonBits => ({
  userId: p.user_id,
  name: p.name,
  handle: p.handle,
  avatarMediaId: p.avatar_media_id,
  institution: p.institution,
  headline: p.headline,
})

function ContactAct({ p }: { p: FoundPerson }) {
  const qc = useQueryClient()
  const nav = useNav()
  const me = useMe()
  const sum = useFollowSummary(p.user_id === me.id ? null : p.user_id)
  const contacts = useContactPeople(me.id)
  const [busy, setBusy] = useState(false)
  if (!p.handle || p.user_id === me.id || !sum.data) return null
  /* 12-12: 联系人 = 互相关注. 私信 while we follow each other; otherwise 关注 / 回关 */
  if (sum.data.mutual) {
    const contact = contacts.data?.find((c) => c.id === p.user_id)
    return (
      <button
        type="button"
        className="btn primary sm press"
        disabled={busy}
        onClick={async () => {
          if (contact?.conversationId)
            return void nav.push({
              n: "chat",
              id: contact.conversationId,
              p: contact.contactId
                ? { kind: "dm", contactId: contact.contactId }
                : { kind: "dm" },
            })
          setBusy(true)
          try {
            const c = await openMutualDm(qc, p.user_id)
            if (c.conversation_id)
              void nav.push({
                n: "chat",
                id: String(c.conversation_id),
                p: { kind: "dm", contactId: c.id },
              })
          } catch (e) {
            toast(errText(e))
          } finally {
            setBusy(false)
          }
        }}
      >
        私信
      </button>
    )
  }
  return (
    <FollowBtn
      userId={p.user_id}
      name={p.name}
      iFollow={sum.data.i_follow}
      followsMe={sum.data.follows_me}
    />
  )
}

function Person({ p }: { p: FoundPerson }) {
  const nav = useNav()
  const who = bits(p)
  const open = () => void nav.push(personRoute(who))
  return (
    <div className="cand pa-found-c">
      {p.handle ? (
        <button type="button" className="pcell" onClick={open}>
          <PersonAv p={who} />
          <span className="nm">
            <b>{p.name}</b>
            {p.institution || p.headline ? (
              <small>
                <Inst p={who} />
                {p.institution && p.headline ? " · " : null}
                {p.headline}
              </small>
            ) : null}
          </span>
        </button>
      ) : (
        <div className="pcell">
          <PersonAv p={who} />
          <span className="nm">
            <b>{p.name}</b>
            {p.headline ? <small>{p.headline}</small> : null}
          </span>
        </div>
      )}
      {p.reasons.length ? <p className="why">{p.reasons.join("；")}</p> : null}
      <div className="act pa-found-acts">
        {p.handle ? (
          <button type="button" className="btn line sm press" onClick={open}>
            看主页
          </button>
        ) : null}
        <ContactAct p={p} />
      </div>
    </div>
  )
}

function PostHit({ post }: { post: FoundPost }) {
  const nav = useNav()
  const asPerson: FoundPerson = {
    user_id: post.author_id,
    name: post.author_name,
    handle: post.author_handle,
    avatar_media_id: post.author_avatar_media_id,
    headline: post.summary || null,
    institution: null,
    reasons: post.reasons ?? [],
  }
  const tags = [
    ...(post.seeking ?? []).map((t) => `在找：${t}`),
    ...(post.offering ?? []).map((t) => `提供：${t}`),
  ]
  return (
    <div className="cand pa-found-c pa-post-hit">
      <button
        type="button"
        className="pcell"
        onClick={() => void nav.push({ n: "post", id: post.post_id })}
      >
        <PersonAv p={bits(asPerson)} />
        <span className="nm">
          <b>{post.author_name} · 供需帖</b>
          {tags.length ? <small>{tags.slice(0, 3).join(" · ")}</small> : null}
        </span>
      </button>
      <p className="why">{post.snippet}</p>
      <div className="act pa-found-acts">
        <button
          type="button"
          className="btn line sm press"
          onClick={() => void nav.push({ n: "post", id: post.post_id })}
        >
          看原帖
        </button>
        <ContactAct p={asPerson} />
      </div>
    </div>
  )
}

export function PeopleFoundCard({
  card,
  session,
  latest,
}: {
  card: PeopleSearchCard
  session: AgentSessionPublic | null
  /** only the newest card offers to publish (an older one would publish an old need) */
  latest: boolean
}) {
  const qc = useQueryClient()
  const people = card.candidates ?? []
  const posts = card.posts ?? []
  const hasAny = people.length > 0 || posts.length > 0
  const publish = () =>
    void send(qc, { session, text: `把需求发出去：${card.query}` })
  return (
    <div className={`req pa-found${hasAny ? " found" : ""}`}>
      <div className="req-top">
        <b>
          <Ico n={hasAny ? "check" : "search"} />
          {people.length
            ? `找到 ${card.count} 位${posts.length ? ` · ${posts.length} 条供需帖` : ""}`
            : posts.length
              ? `找到 ${posts.length} 条相关供需帖`
              : "暂时没找到"}
        </b>
      </div>
      {people.length ? (
        <div className="cands">
          {people.map((p) => (
            <Person key={p.user_id} p={p} />
          ))}
        </div>
      ) : null}
      {posts.length ? (
        <div className="cands pa-post-hits">
          {posts.map((post) => (
            <PostHit key={post.post_id} post={post} />
          ))}
        </div>
      ) : null}
      {latest && session ? (
        hasAny ? (
          <button type="button" className="link pa-found-pub" onClick={publish}>
            没找到合适的？把需求发出去
          </button>
        ) : (
          <div className="row2 pa-acts">
            <button
              type="button"
              className="btn tinted sm press"
              onClick={publish}
            >
              把需求发出去
            </button>
          </div>
        )
      ) : null}
      <p className="ai-mark">
        {hasAny ? "AI 生成 · 关注、发私信都由你自己决定" : "AI 生成"}
      </p>
    </div>
  )
}
