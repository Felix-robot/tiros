import { useMemo } from "react"
import { useQuery } from "@tanstack/react-query"
import qrcode from "qrcode-generator"
import { ChevronRight } from "lucide-react"
import { PublicProfilesService } from "@/client"
import { Cat, Top } from "./Controls"
import { AuthorizedImage } from "./AuthorizedImage"
import type { Pocket } from "./model"
import { profileShareUrl } from "./profileLink"
import { PersonaSelf } from "./Persona"
import type { Board } from "./personaCards"

export function PersonalPage({
  owner,
  pocket,
  back,
  profile,
  editPublic,
  openCard,
  notify,
}: {
  owner: string
  pocket: Pocket
  account: string
  update: (p: Partial<Pocket>) => void
  back: () => void
  profile: () => void
  editPublic: () => void
  openCard: (board: Board) => void
  notify: (s: string) => void
}) {
  const publicProfile = useQuery({
    queryKey: ["public-profile", owner],
    queryFn: async () => {
      const result = await PublicProfilesService.profilesGetMyPublicProfile<false>()
      if (result.error) {
        const status = (result.error as { response?: { status?: number } }).response?.status
        if (status === 404) return null
        throw Error("Profile unavailable")
      }
      return result.data ?? null
    },
  })
  const shareUrl = publicProfile.data?.visibility === "PUBLIC"
    ? profileShareUrl(window.location.origin, publicProfile.data.handle) : ""
  const qrUrl = useMemo(() => {
    if (!shareUrl) return ""
    const qr = qrcode(0, "M")
    qr.addData(shareUrl)
    qr.make()
    return qr.createDataURL(5, 4)
  }, [shareUrl])
  return (
    <>
      <Top title="个人主页" back={back} />
      <section className="ti-scroll contact-profile self-profile">
        <PersonaSelf owner={owner} openCard={openCard} notify={notify} />
        <div className="public-self-profile">
          <h2>公开主页</h2>
          {publicProfile.isLoading && <p>正在读取公开资料…</p>}
          {publicProfile.isError && <p role="status">公开资料读取失败，请稍后重试。</p>}
          {publicProfile.data ? <>
            {publicProfile.data.cover_media_id && <AuthorizedImage id={publicProfile.data.cover_media_id} alt="主页封面" />}
            {publicProfile.data.avatar_media_id && <AuthorizedImage id={publicProfile.data.avatar_media_id} alt="公开头像" />}
            <h1>{publicProfile.data.display_name}</h1>
            <p>@{publicProfile.data.handle}</p>
            {publicProfile.data.institution && <p>{publicProfile.data.institution} · 自填资料，未经认证</p>}
            <p>{publicProfile.data.bio}</p>
            <div className="public-profile-tags"><div>{publicProfile.data.tags.map((tag) => <span key={tag.id}>{tag.text}</span>)}</div></div>
            {publicProfile.data.visibility !== "PUBLIC" && <p>主页当前仅自己可见。</p>}
            {shareUrl && <div className="community-invite-card"><img src={qrUrl} alt="我的公开主页二维码" /><div><button onClick={() => void navigator.clipboard.writeText(shareUrl).then(() => notify("主页链接已复制")).catch(() => notify("复制失败，请稍后重试"))}>复制主页链接</button><a href={qrUrl} download="Tiros-我的主页二维码.gif">保存二维码</a></div></div>}
          </> : !publicProfile.isLoading && !publicProfile.isError && <p>还没有创建公开主页。</p>}
          <button className="primary" onClick={editPublic}>{publicProfile.data ? "编辑公开主页" : "创建公开主页"}</button>
        </div>
        <button className="person-pa-link" onClick={profile}>
          <Cat tone={pocket.tone} />
          <span>我的 Tiros：记忆和相处方式</span>
          <ChevronRight />
        </button>
      </section>
    </>
  )
}
