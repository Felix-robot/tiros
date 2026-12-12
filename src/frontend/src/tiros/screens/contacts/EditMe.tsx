/* 编辑资料 (V9 editme): cover and avatar, name, Tiros 号, bio, school (self-declared), tags with up to three shown on
   the page, and the entries to 三板块 and 「Tiros 眼中的你」. Every write sends If-Match.
   A new account has no public page yet: the first text it saves (一句话介绍, 简介, 学校) creates the page with an
   automatic Tiros 号 (from the email, changeable later). 「允许别人通过名字找到我」 is on by default for a new page
   and sets search_visible (same switch as 隐私 › 谁可以通过搜索找到我). */
import { type QueryClient, useQueryClient } from "@tanstack/react-query"
import { type ChangeEvent, useRef, useState } from "react"
import {
  MediaService,
  PersonaService,
  type ProfileTagsPublic,
  PublicProfilesService,
  type PublicProfileUpsert,
  UsersService,
} from "@/client"
import { ifMatch, MEDIA_PX, uploadMedia, useMediaUrl } from "../../api/base"
import { qk, useMe, useMyProfile } from "../../api/me"
import { Ico } from "../../core/icons"
import { Av, Loading, NavBar, NRow, SearchField, TRow } from "../../core/kit"
import {
  closeLayer,
  openLayer,
  openPrompt,
  Sheet,
  toast,
} from "../../core/layers"
import { useNav } from "../../core/nav"
import { patchAuthor } from "../feed/api"
import { usePrivacy } from "../settings/Privacy"
import "./people.css"
import {
  cardsEmpty,
  ensurePublishConsent,
  errText,
  pk,
  putPublicProfile,
  useMyCards,
  useMyInsights,
  useMyTags,
  useTagLibrary,
} from "./people"

export const HANDLE_RE = /^[a-z][a-z0-9_-]{2,31}$/
const MAX_TAGS = 10
const MAX_FEATURED = 3

/* tags and featured: one PUT at a time, each with the version the last one returned */
let tagQueue: Promise<unknown> = Promise.resolve()
function saveTags(
  qc: QueryClient,
  change: (
    cur: ProfileTagsPublic,
  ) => { tags: string[]; featured: string[] } | string | null,
) {
  tagQueue = tagQueue.then(async () => {
    const cur =
      qc.getQueryData<ProfileTagsPublic>(pk.tags) ??
      (await PersonaService.getMyTags({ throwOnError: true })).data
    const next = change(cur)
    if (next === null) return
    if (typeof next === "string") return toast(next)
    qc.setQueryData<ProfileTagsPublic>(pk.tags, { ...cur, ...next })
    try {
      const res = (
        await PersonaService.putMyTags({
          body: next,
          headers: ifMatch(cur.version),
          throwOnError: true,
        })
      ).data
      qc.setQueryData(pk.tags, res)
      // tags and cards share one version on the server
      void qc.invalidateQueries({ queryKey: pk.cards })
      void qc.invalidateQueries({ queryKey: ["tiros", "people", "page"] })
    } catch (e) {
      qc.setQueryData(pk.tags, cur)
      void qc.invalidateQueries({ queryKey: pk.tags })
      toast(errText(e))
    }
  })
  return tagQueue
}
const same = (a: string, b: string) => a.toLowerCase() === b.toLowerCase()

/** a valid Tiros 号 to start from: the email's name part, cleaned up; the user can change it */
export function suggestHandle(email: string, salt = false) {
  let h = (email.split("@")[0] ?? "").toLowerCase().replace(/[^a-z0-9_-]/g, "")
  if (!/^[a-z]/.test(h)) h = `u${h}`
  h = h.slice(0, salt ? 26 : 32)
  if (h.length < 3) h = `${h}${"tiros".slice(0, 3 - h.length)}`
  if (salt) h = `${h}${Math.floor(1000 + Math.random() * 9000)}`
  return HANDLE_RE.test(h)
    ? h
    : `tiros${Math.floor(1000 + Math.random() * 9000)}`
}

export function toggleTag(qc: QueryClient, t: string) {
  return saveTags(qc, (cur) => {
    if (cur.tags.some((x) => same(x, t)))
      return {
        tags: cur.tags.filter((x) => !same(x, t)),
        featured: cur.featured.filter((x) => !same(x, t)),
      }
    if (cur.tags.length >= MAX_TAGS)
      return `最多 ${MAX_TAGS} 个标签，先移除一个`
    return { tags: [...cur.tags, t], featured: cur.featured }
  })
}
/* The server always shows 3 tags: the starred ones, then the rest in list order. So un-starring moves the tag to
   the end of the list (the next one takes its place), and starring a 4th replaces the last starred one. */
function toggleFeatured(qc: QueryClient, t: string) {
  return saveTags(qc, (cur) => {
    if (cur.featured.includes(t)) {
      if (cur.tags.length <= MAX_FEATURED)
        return `标签不超过 ${MAX_FEATURED} 个时，都会显示在主页上`
      return {
        tags: [...cur.tags.filter((x) => x !== t), t],
        featured: cur.featured.filter((x) => x !== t),
      }
    }
    if (cur.featured.length < MAX_FEATURED)
      return { tags: cur.tags, featured: [...cur.featured, t] }
    const out = cur.featured[cur.featured.length - 1]
    toast(`主页最多显示 ${MAX_FEATURED} 个标签，「${out}」不再显示`)
    return {
      tags: [...cur.tags.filter((x) => x !== out), out],
      featured: [...cur.featured.slice(0, MAX_FEATURED - 1), t],
    }
  })
}

/** 添加标签: the tag library first (方向 / 技能 / 身份), or the user's own words (≤20 字) */
function TagSheet() {
  const qc = useQueryClient()
  const tags = useMyTags()
  const lib = useTagLibrary()
  const [q, setQ] = useState("")
  const mine = tags.data?.tags ?? []
  const has = (t: string) => mine.some((x) => same(x, t))
  const s = q.trim()
  const groups: [string, string[]][] = [
    ["方向", lib.data?.direction ?? []],
    ["技能", lib.data?.skill ?? []],
    ["身份", lib.data?.identity ?? []],
  ]
  const all = groups.flatMap(([, xs]) => xs)
  const shown = groups.map(
    ([t, xs]) =>
      [
        t,
        s ? xs.filter((x) => x.toLowerCase().includes(s.toLowerCase())) : xs,
      ] as [string, string[]],
  )
  const custom = s && !all.some((x) => same(x, s)) && !has(s)
  const add = (t: string) => {
    if (t.length > 20) return toast("每个标签最多 20 个字")
    void toggleTag(qc, t)
  }
  return (
    <Sheet
      title="添加标签"
      left={null}
      right={{ label: "完成", onClick: () => void closeLayer() }}
      snaps={[0.9]}
      cls="pp-tagsheet"
    >
      <p className="foot pp-tagsheet-n">
        已选 {mine.length}/{MAX_TAGS} · 点按添加，再点一次移除
      </p>
      <SearchField
        value={q}
        onChange={setQ}
        placeholder="搜索标签，或输入你自己的标签"
      />
      {custom ? (
        <div className="glist">
          <button
            type="button"
            className="row press add"
            onClick={() => add(s)}
          >
            <span className="tx">
              <b>添加「{s}」</b>
            </span>
            <Ico n="plus" c="chev" />
          </button>
        </div>
      ) : null}
      {lib.isPending ? <Loading /> : null}
      {shown.map(([t, xs]) =>
        xs.length ? (
          <div key={t}>
            <div className="cap">{t}</div>
            <div className="tags">
              {xs.map((x) => (
                <button
                  type="button"
                  key={x}
                  className={`tag press ${has(x) ? "sel" : ""}`}
                  aria-pressed={has(x)}
                  onClick={() => add(x)}
                >
                  {has(x) ? <Ico n="check" /> : null}
                  {x}
                </button>
              ))}
            </div>
          </div>
        ) : null,
      )}
    </Sheet>
  )
}

export function EditMeScreen() {
  const me = useMe()
  const nav = useNav()
  const qc = useQueryClient()
  const prof = useMyProfile()
  const tags = useMyTags()
  const cards = useMyCards()
  const ins = useMyInsights()
  const cover = useMediaUrl(prof.data?.cover_media_id, MEDIA_PX.cover)
  const [busy, setBusy] = useState<"" | "avatar" | "cover">("")
  const priv = usePrivacy()
  /* before the page exists: whether the new page will be searchable (on by default, the user can turn it off) */
  const [findDraft, setFindDraft] = useState(true)
  const coverIn = useRef<HTMLInputElement>(null)
  const avatarIn = useRef<HTMLInputElement>(null)
  const p = prof.data

  /* optimistic: the row shows the new value at once; the server's copy (new version) replaces it, a failure puts
     the old one back */
  const savePublic = async (patch: Partial<PublicProfileUpsert>) => {
    if (!p) return false
    qc.setQueryData(qk.myProfile, { ...p, ...patch })
    try {
      qc.setQueryData(qk.myProfile, await putPublicProfile(p, patch))
      return true
    } catch (e) {
      qc.setQueryData(qk.myProfile, p)
      void qc.invalidateQueries({ queryKey: qk.myProfile })
      toast(errText(e))
      return false
    }
  }

  /** creates the public page; extra = the text being saved with it. false when it did not happen */
  const create = async (
    handle: string,
    extra: Partial<PublicProfileUpsert> = {},
    quietTaken = false,
  ): Promise<boolean | "taken"> => {
    const pub = await ensurePublishConsent("page")
    try {
      const v = (
        await PublicProfilesService.profilesPutMyPublicProfile({
          body: {
            handle,
            display_name: me.name || handle,
            bio: "",
            institution: "",
            visibility: pub ? "PUBLIC" : "PRIVATE",
            search_visible: pub && findDraft,
            recommend_visible: true,
            reply_history_visible: false,
            ...extra,
          },
          throwOnError: true,
        })
      ).data
      qc.setQueryData(qk.myProfile, v)
      void qc.invalidateQueries({ queryKey: pk.page(me.id) })
      toast(pub ? "已保存，主页已创建" : "已保存，主页现在仅自己可见", "check")
      return true
    } catch (e) {
      const code = (e as { response?: { data?: { code?: string } } }).response
        ?.data?.code
      if (code === "HANDLE_TAKEN" && quietTaken) return "taken"
      toast(errText(e))
      return code === "HANDLE_TAKEN" ? "taken" : false
    }
  }

  /** no page yet: create it with an automatic Tiros 号 (from the email; changeable later under 「Tiros 号」),
     together with `extra`. Testers did not know what a 号 was, so this no longer asks. */
  const setUp = async (extra: Partial<PublicProfileUpsert> = {}) => {
    for (let tries = 0; tries < 4; tries++) {
      const r = await create(
        suggestHandle(me.email, tries > 0),
        extra,
        tries < 3,
      )
      if (r !== "taken") return r
    }
    return false
  }

  const setFind = async (on: boolean) => {
    if (!p) return setFindDraft(on)
    const goPublic = on && p.visibility === "PRIVATE"
    if (goPublic && !(await ensurePublishConsent("page"))) return
    const ok = await savePublic({
      search_visible: on,
      recommend_visible:
        on && (priv.data?.tiros_recommendable ?? p.recommend_visible),
      ...(goPublic ? { visibility: "PUBLIC" as const } : {}),
    })
    if (ok) toast(on ? "别人现在可以搜到你" : "别人现在搜不到你", "check")
  }

  const editName = async () => {
    const v = await openPrompt({
      title: "修改名字",
      value: me.name,
      max: 40,
      validate: (x) => (x ? null : "名字不能为空"),
    })
    if (v == null || v === me.name) return
    /* optimistic: the new name shows at once, the old one comes back on failure */
    const acc = qc.getQueryData<{ full_name?: string | null }>(qk.me)
    if (acc) qc.setQueryData(qk.me, { ...acc, full_name: v })
    if (p) qc.setQueryData(qk.myProfile, { ...p, display_name: v })
    try {
      await UsersService.updateUserMe({
        body: { full_name: v },
        throwOnError: true,
      })
      void qc.invalidateQueries({ queryKey: qk.me })
      if (p && !(await savePublic({ display_name: v }))) return
      void qc.invalidateQueries({ queryKey: pk.page(me.id) })
      patchAuthor(qc, me.id, { name: v })
      toast("已保存", "check")
    } catch (e) {
      if (acc) qc.setQueryData(qk.me, acc)
      if (p) qc.setQueryData(qk.myProfile, p)
      toast(errText(e))
    }
  }
  const editHandle = async () => {
    const v = await openPrompt({
      title: p ? "修改 Tiros 号" : "设置 Tiros 号",
      value: p?.handle ?? suggestHandle(me.email),
      max: 32,
      placeholder: "以小写字母开头，3–32 位",
      hint: p
        ? "Tiros 号就是你的用户名，类似微信号，别人可以搜它找到你。改了以后，旧的主页链接和二维码会失效。"
        : "Tiros 号就是你的用户名，类似微信号，别人可以搜它找到你。",
      ok: p ? "保存" : "创建主页",
      validate: (x) =>
        HANDLE_RE.test(x.toLowerCase())
          ? null
          : "以小写字母开头，3–32 位，只能用小写字母、数字、_ 和 -",
    })
    if (v == null) return
    const h = v.toLowerCase()
    if (!p) return void create(h)
    if (h !== p.handle && (await savePublic({ handle: h }))) {
      patchAuthor(qc, me.id, { handle: h })
      toast("已保存", "check")
    }
  }
  const editText = async (key: "headline" | "bio" | "institution") => {
    const o = {
      headline: {
        title: "一句话介绍",
        max: 60,
        placeholder: "如：交互设计研一，在找做小程序的伙伴",
        hint: "显示在名字下面，也会出现在好友列表和搜索结果里。",
      },
      bio: {
        title: "简介",
        max: 160,
        placeholder: "多说几句你在做什么（选填）",
        hint: undefined,
      },
      institution: {
        title: "学校 / 机构（自填）",
        max: 60,
        placeholder: "学校、公司或组织（选填）",
        hint: "自己填写，主页上会标「自填 · 未认证」。",
      },
    }[key]
    const cur = p?.[key] ?? ""
    const v = await openPrompt({ ...o, value: cur, multiline: key === "bio" })
    if (v == null || v === cur) return
    if (!p) return void setUp({ [key]: v })
    if (await savePublic({ [key]: v })) toast("已保存", "check")
  }

  const upload = async (file: File, kind: "avatar" | "cover") => {
    let page = p
    if (!page) {
      // no page yet: create it (automatic Tiros 号) and then attach the picture
      if ((await setUp()) !== true) return
      page = qc.getQueryData<typeof p>(qk.myProfile) ?? null
      if (!page) return
    }
    setBusy(kind)
    let id = ""
    try {
      id = await uploadMedia(
        file,
        kind === "avatar" ? "PROFILE_AVATAR" : "PROFILE_COVER",
      )
      await MediaService.bindProfileMedia({
        headers: ifMatch(page.version),
        body: { media_id: id, role: kind === "avatar" ? "AVATAR" : "COVER" },
        throwOnError: true,
      })
      await qc.invalidateQueries({ queryKey: qk.myProfile })
      if (kind === "avatar") patchAuthor(qc, me.id, { avatar: id })
      toast(kind === "avatar" ? "已更换头像" : "已更换封面", "check")
    } catch (e) {
      if (id)
        void MediaService.discardMedia({ path: { media_id: id } }).catch(
          () => undefined,
        )
      void qc.invalidateQueries({ queryKey: qk.myProfile })
      toast(errText(e))
    } finally {
      setBusy("")
    }
  }
  const picked =
    (kind: "avatar" | "cover") => (e: ChangeEvent<HTMLInputElement>) => {
      const f = e.target.files?.[0]
      e.target.value = ""
      if (f) void upload(f, kind)
    }

  if (prof.isPending)
    return (
      <>
        <NavBar t="编辑资料" />
        <div className="scroll em">
          <Loading />
        </div>
      </>
    )

  const tagList = tags.data?.tags ?? []
  const featured = tags.data?.featured ?? []
  const cardsLine = cardsEmpty(cards.data) ? "未填写" : "已填写"
  const pending = ins.data?.pending_count ?? 0

  return (
    <>
      <NavBar t="编辑资料" />
      <div className="scroll em">
        <input
          ref={coverIn}
          type="file"
          accept="image/png,image/jpeg,image/webp"
          hidden
          onChange={picked("cover")}
        />
        <input
          ref={avatarIn}
          type="file"
          accept="image/png,image/jpeg,image/webp"
          hidden
          onChange={picked("avatar")}
        />
        <div className="em-media">
          <button
            type="button"
            className={`cover em-cover ${cover ? "has-img" : ""} c-self`}
            aria-label="更换封面"
            disabled={!!busy}
            onClick={() => coverIn.current?.click()}
          >
            {cover ? <img src={cover} alt="" /> : null}
            <span className="em-cam">
              <span className={`cam-dot ${busy === "cover" ? "pp-busy" : ""}`}>
                <Ico n="camera" />
              </span>
            </span>
          </button>
          <button
            type="button"
            className="em-av"
            aria-label="更换头像"
            disabled={!!busy}
            onClick={() => avatarIn.current?.click()}
          >
            <Av name={me.name} id={me.id} src={me.avatarUrl} cls="xl" self />
            <span className="em-cam">
              <span className={`cam-dot ${busy === "avatar" ? "pp-busy" : ""}`}>
                <Ico n="camera" />
              </span>
            </span>
          </button>
        </div>
        {p ? null : (
          <p className="foot pp-setup">
            还没有主页。填写下面任意一项就会创建主页，并自动生成 Tiros
            号（类似微信号，之后可以改），别人就能找到你。
          </p>
        )}
        <div className="glist">
          <NRow t="名字" val={me.name} onClick={() => void editName()} />
          <NRow
            t="Tiros 号"
            val={p?.handle ?? "填写资料后自动生成"}
            onClick={() => void editHandle()}
          />
          <NRow
            t="一句话介绍"
            val={p?.headline || "未填写"}
            onClick={() => void editText("headline")}
          />
          <NRow
            t="简介"
            val={p?.bio || "未填写"}
            onClick={() => void editText("bio")}
          />
          <NRow
            t="学校 / 机构"
            val={p?.institution || "未填写"}
            onClick={() => void editText("institution")}
          />
        </div>
        <div className="glist pp-gap">
          <TRow
            t="允许别人通过名字找到我"
            sub="别人可以用名字或 Tiros 号搜到你、关注你"
            on={p ? p.visibility !== "PRIVATE" && p.search_visible : findDraft}
            onChange={(on) => void setFind(on)}
          />
        </div>
        <div className="cap">
          标签
          <span className="cap-r">
            {tags.data ? `${tagList.length}/${MAX_TAGS}` : ""}
          </span>
        </div>
        <div className="glist tags-edit">
          {tagList.length ? (
            tagList.map((t) => {
              const on = featured.includes(t)
              return (
                <div className="row" key={t}>
                  <span className="tx">
                    <b>{t}</b>
                    {on ? <small>显示在主页上</small> : null}
                  </span>
                  <button
                    type="button"
                    className={`icon-btn pp-star ${on ? "on" : ""}`}
                    aria-pressed={on}
                    aria-label={on ? `不在主页显示 ${t}` : `在主页显示 ${t}`}
                    onClick={() => void toggleFeatured(qc, t)}
                  >
                    <Ico n="star4" />
                  </button>
                  <button
                    type="button"
                    className="icon-btn rm"
                    aria-label={`移除 ${t}`}
                    onClick={() => void toggleTag(qc, t)}
                  >
                    <Ico n="minus" />
                  </button>
                </div>
              )
            })
          ) : (
            <div className="row">
              <span className="tx">
                <b className="dim">还没有标签</b>
              </span>
            </div>
          )}
          <button
            type="button"
            className="row press add"
            onClick={() => openLayer(<TagSheet />, "sheet")}
          >
            <span className="tx">
              <b>添加标签</b>
            </span>
            <Ico n="plus" c="chev" />
          </button>
        </div>
        <p className="foot">
          主页上显示 {MAX_FEATURED}{" "}
          个带星标的标签。取消一个星标，列表里的下一个标签会补上。
        </p>
        <div className="glist pp-gap">
          <NRow
            t="三板块"
            sub="在做什么、希望获得什么帮助、我能提供什么帮助"
            val={cards.data ? cardsLine : ""}
            onClick={() => void nav.push({ n: "cards" })}
          />
          <NRow
            t="Tiro 眼中的你"
            sub="AI 生成，你确认后才会展示"
            val={pending ? `${pending} 条待确认` : ""}
            onClick={() => void nav.push({ n: "insights" })}
          />
        </div>
      </div>
    </>
  )
}
