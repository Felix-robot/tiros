/* 发帖 (V9 compose): media strip · text · # 频道 / @ 用户 · channel, visibility and the AI label. 存草稿 and 发布
   sit at the top right. Images upload as soon as they are picked and are bound to the post when it is published;
   the draft keeps text, images, channel, visibility and the AI label, and comes back as it was left. */
import { useQueryClient } from "@tanstack/react-query"
import {
  type ChangeEvent,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react"
import { ContentService, MediaService, type PostCreate } from "@/client"
import {
  IMAGE_ACCEPT,
  ifMatch,
  MEDIA_PX,
  uploadMedia,
  useMediaUrl,
} from "../../api/base"
import { Ico } from "../../core/icons"
import { Circle, errorText, Hdr, NRow, TRow, UpProg } from "../../core/kit"
import {
  closeLayer,
  openActions,
  openPicker,
  openSheet,
  type PickOpt,
  PickRows,
  toast,
} from "../../core/layers"
import { type Route, useNav } from "../../core/nav"
import { clientId, uid } from "../../core/util"
import type { StickerMessage } from "../../stickers/catalog"
import { StickerPanel } from "../../stickers/StickerPanel"
import {
  StickerPic,
  type StickerRef,
  stickerOf,
} from "../../stickers/StickerView"
import {
  type Draft,
  feedPos,
  joinedInOrder,
  loadDraft,
  local,
  type Person,
  prependPost,
  saveDraft,
  setJoined,
  useChannels,
  VIS,
  type Vis,
} from "./api"
import { openPeoplePicker } from "./pick"

const MAX_IMAGES = 4
const MAX_STICKERS = 4
const MAX_TEXT = 1000

interface Img {
  key: string
  /** local preview while (and after) it uploads */
  local: string | null
  /** media id once uploaded */
  id: string | null
  /** the picked file, kept so a failed upload can be tried again */
  file?: File
  /** why the upload failed (the thumbnail stays, tap it to try again) */
  err?: string
  /** upload progress 0–1 while it goes up */
  prog?: number
}
type Last = { vis: "ONLY" | "EXCEPT"; audience: Person[] }

const status = (e: unknown) =>
  (e as { response?: { status?: number } }).response?.status
const discard = (ids: string[]) => {
  for (const id of ids)
    void MediaService.discardMedia({ path: { media_id: id } }).catch(() => {})
}
const names = (ps: Person[]) => ps.map((p) => p.name).join("、")
const shape = (
  d: Pick<
    Draft,
    "text" | "channelId" | "vis" | "audience" | "ai" | "media" | "stickers"
  >,
) =>
  JSON.stringify([
    d.text.trim(),
    d.channelId,
    d.vis,
    d.audience.map((a) => a.id),
    d.ai,
    d.media,
    d.stickers ?? [],
  ])

function CpImg({
  img,
  onRemove,
  onRetry,
}: {
  img: Img
  onRemove: () => void
  onRetry: () => void
}) {
  const remote = useMediaUrl(img.local ? null : img.id, MEDIA_PX.grid)
  const src = img.local ?? remote
  const busy = !img.id && !img.err
  return (
    <div
      className={`cp-img ${busy ? "busy" : ""} ${img.err ? "fail" : ""}`}
      aria-busy={busy || undefined}
    >
      {src ? (
        <img
          src={src}
          alt=""
          onError={(e) => {
            /* a preview this browser cannot draw (HEIC on a desktop) shows no broken-image icon */
            e.currentTarget.style.visibility = "hidden"
          }}
        />
      ) : null}
      {busy ? <UpProg prog={img.prog} /> : null}
      {img.err ? (
        <button
          type="button"
          className="cp-retry"
          aria-label={`上传失败：${img.err}。点按重试`}
          onClick={onRetry}
        >
          <Ico n="refresh" />
          <span>重试</span>
        </button>
      ) : null}
      <button
        type="button"
        className="cp-x"
        aria-label="移除"
        onClick={onRemove}
      >
        <Ico n="close" />
      </button>
    </div>
  )
}

export function ComposeScreen({ r }: { r: Route }) {
  const nav = useNav()
  const qc = useQueryClient()
  const chs = useChannels()
  const [start] = useState(() => {
    const saved = loadDraft()
    const d: Draft = saved ?? {
      text: "",
      channelId: r.id ?? null,
      vis: "PUBLIC",
      audience: [],
      ai: false,
      media: [],
    }
    return { saved, d, base: shape(d) }
  })
  const [text, setText] = useState(start.d.text)
  const [channelId, setChannelId] = useState<string | null>(start.d.channelId)
  const [vis, setVis] = useState<Vis>(start.d.vis)
  const [audience, setAudience] = useState<Person[]>(start.d.audience)
  const [ai, setAi] = useState(start.d.ai)
  const [imgs, setImgs] = useState<Img[]>(() =>
    start.d.media.map((id) => ({ key: id, local: null, id })),
  )
  const [last, setLast] = useState<Last | null>(() =>
    local.get<Last | null>("lastAudience", null),
  )
  const [sending, setSending] = useState(false)
  /* stickers from the 😊 panel: shown under the text, sent as content_json {"stickers": [...]} */
  const [stickers, setStickers] = useState<Record<string, string>[]>(
    start.d.stickers ?? [],
  )
  const [panel, setPanel] = useState(false)
  const ta = useRef<HTMLTextAreaElement>(null)
  const file = useRef<HTMLInputElement>(null)
  const caret = useRef<number | null>(null)
  const postKey = useRef(clientId())
  const uploaded = useRef(new Set<string>())
  const removed = useRef(new Set<string>())
  const alive = useRef(true)
  const left = useRef(false)
  const savedIds = start.saved?.media ?? []

  const draft = (): Draft => ({
    text,
    channelId,
    vis,
    audience,
    ai,
    media: imgs.flatMap((i) => (i.id ? [i.id] : [])),
    stickers,
  })
  const dirty =
    shape({
      text,
      channelId,
      vis,
      audience,
      ai,
      media: imgs.map((i) => i.key),
      stickers,
    }) !== start.base
  const can = !!text.trim() || imgs.length > 0 || stickers.length > 0
  const insertText = (t: string) => {
    const i = Math.min(caret.current ?? text.length, text.length)
    setText((text.slice(0, i) + t + text.slice(i)).slice(0, MAX_TEXT))
    caret.current = i + t.length
  }
  const addSticker = (m: StickerMessage) => {
    if (stickers.length >= MAX_STICKERS)
      return toast(`一条帖子最多 ${MAX_STICKERS} 个表情`)
    setStickers((xs) => [...xs, m.content_json])
  }
  const ch = chs.data?.find((c) => c.id === channelId)

  useEffect(() => {
    if (start.saved) toast("已恢复上次的草稿")
  }, [start.saved])

  /* the text grows with what is written */
  // biome-ignore lint/correctness/useExhaustiveDependencies: re-measure whenever the text changes
  useLayoutEffect(() => {
    const t = ta.current
    if (!t) return
    t.style.height = "auto"
    t.style.height = `${t.scrollHeight}px`
  }, [text])

  /* leaving without answering (the system back): keep what was written instead of losing it */
  const latest = useRef({ dirty, draft: draft(), imgs })
  latest.current = { dirty, draft: draft(), imgs }
  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
      const s = latest.current
      for (const i of s.imgs) if (i.local) URL.revokeObjectURL(i.local)
      if (!left.current && s.dirty) saveDraft(s.draft)
    }
  }, [])

  const leave = async () => {
    left.current = true
    await nav.pop()
  }

  const keep = async () => {
    const d = draft()
    saveDraft(d)
    discard(savedIds.filter((id) => !d.media.includes(id)))
    await leave()
    toast("已存入草稿", "check")
  }

  const drop = async () => {
    discard(
      imgs.flatMap((i) => (i.id && uploaded.current.has(i.id) ? [i.id] : [])),
    )
    await leave()
  }

  const back = () => {
    if (!dirty) return void leave()
    openActions("是否保存本次编辑内容？", undefined, [
      { label: "保存并退出", onClick: () => void keep() },
      { label: "直接退出", style: "danger", onClick: () => void drop() },
      { label: "取消" },
    ])
  }

  const onFiles = async (e: ChangeEvent<HTMLInputElement>) => {
    const files = [...(e.target.files ?? [])]
    e.target.value = ""
    const room = MAX_IMAGES - imgs.length
    if (files.length > room) toast(`一条帖子最多 ${MAX_IMAGES} 张图片`)
    const picked = files.slice(0, Math.max(0, room)).map((f) => ({
      f,
      img: { key: `l${uid()}`, local: URL.createObjectURL(f), id: null } as Img,
    }))
    if (!picked.length) return
    setImgs((xs) => [...xs, ...picked.map((p) => ({ ...p.img, file: p.f }))])
    await Promise.all(picked.map(({ f, img }) => upload(img.key, f)))
  }

  /* upload one picked image; on failure the thumbnail stays with 重试 and the reason is shown */
  const upload = async (key: string, f: File) => {
    try {
      let shown = -1
      const id = await uploadMedia(f, "POST_IMAGE", {
        onProgress: (p) => {
          /* a re-render every few percent is plenty */
          if (p < 1 && p - shown < 0.03) return
          shown = p
          if (alive.current)
            setImgs((xs) =>
              xs.map((x) => (x.key === key ? { ...x, prog: p } : x)),
            )
        },
      })
      uploaded.current.add(id)
      if (!alive.current || removed.current.has(key)) return discard([id])
      setImgs((xs) =>
        xs.map((x) =>
          x.key === key
            ? { ...x, id, err: undefined, file: undefined, prog: undefined }
            : x,
        ),
      )
    } catch (err) {
      if (!alive.current || removed.current.has(key)) return
      const why = errorText(err)
      setImgs((xs) =>
        xs.map((x) =>
          x.key === key ? { ...x, err: why, prog: undefined } : x,
        ),
      )
      toast(why)
    }
  }

  const retryImg = (img: Img) => {
    if (!img.file) return removeImg(img)
    setImgs((xs) =>
      xs.map((x) => (x.key === img.key ? { ...x, err: undefined } : x)),
    )
    void upload(img.key, img.file)
  }

  const removeImg = (img: Img) => {
    removed.current.add(img.key)
    setImgs((xs) => xs.filter((x) => x.key !== img.key))
    if (img.local) URL.revokeObjectURL(img.local)
    if (img.id && uploaded.current.has(img.id)) discard([img.id])
  }

  const pickChannel = async () => {
    const list = chs.data ?? []
    const opts: PickOpt[] = [
      { id: "", label: "不选频道" },
      ...joinedInOrder(list).map((c) => ({
        id: c.id,
        label: c.name,
        sub: c.description,
      })),
      ...list
        .filter((c) => !c.joined)
        .map((c) => ({
          id: c.id,
          label: c.name,
          sub: `未加入，选中即加入 · ${c.description}`,
        })),
    ]
    const id = await openPicker("频道", opts, channelId ?? "", {
      note: "频道就是这条帖子的话题。选未加入的频道会同时加入它。",
    })
    if (id == null) return
    if (!id) return setChannelId(null)
    /* the choice shows at once; an unjoined channel is joined in the background (and again on 发布) */
    const before = channelId
    setChannelId(id)
    const c = list.find((x) => x.id === id)
    if (c && !c.joined) {
      if (await setJoined(qc, c, true)) toast(`已加入「${c.name}」`)
      else if (alive.current) setChannelId((cur) => (cur === id ? before : cur))
    }
  }

  const pickMention = () =>
    openPeoplePicker({
      title: "@ 用户",
      sel: [],
      needHandle: true,
      done: (ps) => {
        const at = ps
          .flatMap((p) => (p.handle ? [`@${p.handle} `] : []))
          .join("")
        if (!at) return
        const i = Math.min(caret.current ?? text.length, text.length)
        setText((text.slice(0, i) + at + text.slice(i)).slice(0, MAX_TEXT))
        caret.current = i + at.length
      },
    })

  const pickAudience = (k: "ONLY" | "EXCEPT") => {
    void closeLayer(true)
    openPeoplePicker({
      title: VIS[k].label,
      sel: vis === k ? audience : [],
      done: (ps) => {
        if (!ps.length) return
        setVis(k)
        setAudience(ps)
        const l = { vis: k, audience: ps }
        setLast(l)
        local.set("lastAudience", l)
      },
    })
  }

  const openVis = () =>
    openSheet({
      title: "谁可以看",
      left: null,
      cls: "picker",
      children: (
        <>
          <div className="glist pick" role="radiogroup" aria-label="可见范围">
            <PickRows<Vis>
              opts={[
                { id: "PUBLIC", label: VIS.PUBLIC.label, icon: "globe" },
                { id: "MUTUAL", label: VIS.MUTUAL.label, icon: "users" },
                { id: "SELF", label: VIS.SELF.label, icon: "lock" },
              ]}
              value={vis}
              onPick={(v) => {
                setVis(v)
                setAudience([])
                void closeLayer()
              }}
            />
          </div>
          <div className="glist pick">
            {(["ONLY", "EXCEPT"] as const).map((k) => (
              // biome-ignore lint/a11y/useSemanticElements: V9 picker row, the same markup as core PickRows
              <button
                type="button"
                key={k}
                className="row press pk"
                role="radio"
                aria-checked={vis === k}
                onClick={() => pickAudience(k)}
              >
                <span className="gi">
                  <Ico n={k === "ONLY" ? "userplus" : "removeuser"} />
                </span>
                <span className="tx">
                  <b>{VIS[k].label}</b>
                  {vis === k ? <small>{names(audience)}</small> : null}
                </span>
                <span className="tick" aria-hidden="true">
                  <Ico n="check" />
                </span>
                <Ico n="chev" c="chev" />
              </button>
            ))}
            {last?.audience.length ? (
              <button
                type="button"
                className="row press vis-last"
                onClick={() => {
                  setVis(last.vis)
                  setAudience(last.audience)
                  void closeLayer()
                }}
              >
                <span className="tx">
                  <b>上次选择的人</b>
                  <small>
                    {VIS[last.vis].label} · {names(last.audience)}
                  </small>
                </span>
              </button>
            ) : null}
          </div>
        </>
      ),
    })

  const publish = async () => {
    if (sending) return
    const body = text.trim()
    if (!body && !stickers.length) return toast("写几句文字再发布")
    if (imgs.some((i) => i.err))
      return toast("有图片没传上去，点图片上的「重试」或移除它")
    if (imgs.some((i) => !i.id)) return toast("图片还在上传，请稍等")
    setSending(true)
    try {
      /* posting to a channel needs membership: join it now if the background join has not landed */
      if (ch && !ch.joined && !(await setJoined(qc, ch, true))) return
      const payload: PostCreate = {
        client_post_id: postKey.current,
        body,
        channel_id: channelId,
        visibility: vis,
        audience_user_ids:
          vis === "ONLY" || vis === "EXCEPT" ? audience.map((a) => a.id) : [],
        ai_declared: ai,
        ...(stickers.length ? { content_json: { stickers } } : {}),
      } as PostCreate
      let post = (
        await ContentService.createPost({ body: payload, throwOnError: true })
      ).data
      const ids = imgs.flatMap((i) => (i.id ? [i.id] : []))
      if (ids.length && !post.media.length) {
        try {
          await MediaService.bindPostMedia({
            path: { post_id: post.id },
            headers: ifMatch(post.version),
            body: { media_ids: ids },
            throwOnError: true,
          })
        } catch (e) {
          const fresh = (
            await ContentService.getPost({
              path: { post_id: post.id },
              throwOnError: true,
            })
          ).data
          if (!fresh.media.length) {
            /* nothing half-published: take the text-only post back and keep the draft */
            await ContentService.deletePost({
              path: { post_id: post.id },
              headers: ifMatch(fresh.version),
              throwOnError: true,
            }).catch(() => {})
            postKey.current = clientId()
            throw e
          }
        }
        post = (
          await ContentService.getPost({
            path: { post_id: post.id },
            throwOnError: true,
          })
        ).data
      }
      prependPost(qc, post)
      saveDraft(null)
      discard(savedIds.filter((id) => !ids.includes(id)))
      feedPos[""] = 0
      nav.forget({ n: "feed" })
      if (post.channel_id) {
        feedPos[post.channel_id] = 0
        nav.forget({ n: "channel", id: post.channel_id })
      }
      await leave()
      toast("已发布")
    } catch (e) {
      if (status(e) === 409) postKey.current = clientId()
      toast(errorText(e))
    } finally {
      if (alive.current) setSending(false)
    }
  }

  const visText =
    vis === "ONLY" || vis === "EXCEPT"
      ? `${VIS[vis].label} · ${audience.length} 人`
      : VIS[vis].label
  return (
    <>
      <Hdr
        l={<Circle icon="back" label="返回" onClick={back} />}
        c={<span className="hdr-gap" />}
        r={
          <div className="cp-acts">
            <button
              type="button"
              className="btn gray sm"
              disabled={!can || sending}
              onClick={() => void keep()}
            >
              存草稿
            </button>
            <button
              type="button"
              className="btn primary sm"
              disabled={!can || sending}
              onClick={() => void publish()}
            >
              发布
            </button>
          </div>
        }
        cls="compose-hd"
      />
      <div className="scroll cp-scroll">
        <div className="cp-media">
          {imgs.map((img) => (
            <CpImg
              key={img.key}
              img={img}
              onRemove={() => removeImg(img)}
              onRetry={() => retryImg(img)}
            />
          ))}
          {imgs.length < MAX_IMAGES ? (
            <button
              type="button"
              className="cp-add"
              aria-label="添加图片"
              onClick={() => file.current?.click()}
            >
              <Ico n="plus" />
            </button>
          ) : null}
        </div>
        <input
          ref={file}
          type="file"
          accept={IMAGE_ACCEPT}
          multiple
          hidden
          onChange={(e) => void onFiles(e)}
        />
        <textarea
          ref={ta}
          className="cp-text"
          placeholder="分享你的想法、作品或进展"
          maxLength={MAX_TEXT}
          aria-label="帖子内容"
          value={text}
          onChange={(e) => {
            setText(e.target.value)
            caret.current = e.target.selectionStart
          }}
          onSelect={(e) => {
            caret.current = e.currentTarget.selectionStart
          }}
        />
        {stickers.length ? (
          <div className="cp-stk">
            {stickers.map((j, i) => (
              <div className="cp-stk-item" key={`${i}:${j.id ?? j.media_id}`}>
                <StickerPic s={stickerOf(j) as StickerRef} label="表情" />
                <button
                  type="button"
                  className="cp-x"
                  aria-label="移除表情"
                  onClick={() =>
                    setStickers((xs) => xs.filter((_, k) => k !== i))
                  }
                >
                  <Ico n="close" />
                </button>
              </div>
            ))}
          </div>
        ) : null}
        <div className="cp-short">
          <button
            type="button"
            className="tag line press"
            onClick={() => void pickChannel()}
          >
            <Ico n="hash" />
            <span>{ch ? ch.name : "频道"}</span>
          </button>
          <button
            type="button"
            className="tag line press"
            onClick={pickMention}
          >
            <Ico n="at" />
            <span>用户</span>
          </button>
          <button
            type="button"
            className="tag line press"
            aria-expanded={panel}
            onClick={() => {
              ta.current?.blur()
              setPanel((x) => !x)
            }}
          >
            <Ico n={panel ? "keyboard" : "smile"} />
            <span>表情</span>
          </button>
          <span className="cp-count">
            {text.length > MAX_TEXT - 200 ? MAX_TEXT - text.length : ""}
          </span>
        </div>
        {panel ? (
          <div className="cp-panel">
            <StickerPanel onSend={addSticker} onEmoji={insertText} />
          </div>
        ) : null}
        <div className="glist set cp-set">
          <NRow
            icon="grid"
            t="频道"
            val={ch ? ch.name : "不选频道"}
            onClick={() => void pickChannel()}
          />
          <NRow
            icon={
              vis === "PUBLIC" ? "globe" : vis === "SELF" ? "lock" : "users"
            }
            t="可见范围"
            val={visText}
            onClick={openVis}
          />
          <TRow t="含 AI 生成内容" on={ai} onChange={setAi} />
        </div>
      </div>
    </>
  )
}
