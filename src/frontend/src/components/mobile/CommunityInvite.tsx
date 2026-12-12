import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { UsersRound } from "lucide-react"
import { useMemo, useState } from "react"
import qrcode from "qrcode-generator"
import { CommunitiesService } from "@/client"
import { Avatar, Top } from "./Controls"
import { newMobileId } from "./model"
import { inviteCodeFromInput, inviteDaysLeft, inviteShareUrl } from "./inviteLink"
import { problemDetail } from "./problem"
import type { Nav } from "./Social"

const codeStatus = { ACTIVE: "有效", REVOKED: "已撤销", EXPIRED: "已过期", EXHAUSTED: "已用完" }

function qrImage(url: string) {
  if (!url) return ""
  const qr = qrcode(0, "M")
  qr.addData(url)
  qr.make()
  return qr.createDataURL(5, 4)
}

// 界面1 邀请管理: every member sees the current code and QR; owner/moderators can revoke.
export function CommunityInvitePage({ owner, id, back, notify }: {
  owner: string; id: string; back: () => void; notify: (s: string) => void
}) {
  const cache = useQueryClient()
  const [problem, setProblem] = useState("")
  const [showQr, setShowQr] = useState(false)
  const [linkToken, setLinkToken] = useState("")
  const community = useQuery({
    queryKey: ["community", owner, id],
    queryFn: async () => (await CommunitiesService.getCommunity({ path: { community_id: id } })).data,
  })
  const current = useQuery({
    queryKey: ["community-invite-code", owner, id],
    queryFn: async () => (await CommunitiesService.getCurrentInviteCode({ path: { community_id: id } })).data,
    refetchInterval: 30000,
  })
  const history = useQuery({
    queryKey: ["community-invite-codes", owner, id], enabled: !!current.data?.can_revoke,
    queryFn: async () => (await CommunitiesService.getInviteCodeHistory({ path: { community_id: id } })).data,
  })
  const revoke = useMutation({
    mutationFn: async () => (await CommunitiesService.postRevokeInviteCode({ path: { community_id: id } })).data,
    onSuccess: async (next) => {
      setProblem("")
      cache.setQueryData(["community-invite-code", owner, id], next)
      await cache.invalidateQueries({ queryKey: ["community-invite-codes", owner, id] })
      notify("旧邀请码已失效，已生成新的邀请码")
    },
    onError: (error) => setProblem(problemDetail(error, "撤销失败，请刷新后重试。")),
  })
  const link = useMutation({
    mutationFn: async () => (await CommunitiesService.postCommunityInvite({
      path: { community_id: id }, body: {
        expires_at: new Date(Date.now() + 7 * 86400000).toISOString(), max_uses: 100,
      },
    })).data,
    onSuccess: (created) => setLinkToken(created.token),
    onError: () => setProblem("只有管理员可以创建邀请链接。"),
  })
  const code = current.data
  const qrUrl = useMemo(() => qrImage(code?.join_url ?? ""), [code?.join_url])
  const linkUrl = linkToken ? inviteShareUrl(window.location.origin, linkToken) : ""
  const linkQr = useMemo(() => qrImage(linkUrl), [linkUrl])
  function copy(text: string, done: string) {
    void navigator.clipboard.writeText(text).then(() => notify(done)).catch(() => setProblem("复制失败，请手动复制。"))
  }
  return <>
    <Top title="邀请管理" back={back} />
    <section className="ti-scroll invite-manage">
      <div className="invite-manage-head">
        <span><UsersRound /></span>
        <strong>{community.data?.my_alias || community.data?.name || "群聊"}</strong>
        <small>成员凭邀请码或扫码入群，无需审核</small>
      </div>
      {current.isLoading && <p className="empty-note">正在读取邀请码…</p>}
      {current.isError && <p className="problem" role="status">邀请码读取失败。<button type="button" onClick={() => void current.refetch()}>重试</button></p>}
      {code && <article className="invite-code-card">
        <small>邀请码</small>
        <div className="invite-code-value"><b>{code.code}</b><span className="invite-status active">{codeStatus[code.status as keyof typeof codeStatus] ?? code.status}</span></div>
        <dl>
          <div><dt>已使用次数</dt><dd>{code.used_count} / {code.max_uses} 次</dd></div>
          <div><dt>有效期</dt><dd>还剩 {inviteDaysLeft(code.expires_at)} 天 · {new Date(/Z$|[+-]\d\d:\d\d$/.test(code.expires_at) ? code.expires_at : `${code.expires_at}Z`).toLocaleDateString("zh-CN")} 到期</dd></div>
        </dl>
        <div className="invite-code-actions">
          <button type="button" className="primary" onClick={() => setShowQr((value) => !value)}>{showQr ? "收起二维码" : "查看二维码"}</button>
          {code.can_revoke && <button type="button" className="invite-revoke" disabled={revoke.isPending} onClick={() => {
            if (window.confirm("撤销邀请？\n撤销后，该邀请码和二维码将立即失效，并自动生成新的邀请码。")) void revoke.mutateAsync()
          }}>撤销邀请</button>}
        </div>
        {code.can_revoke && <p className="invite-note">撤销后，该邀请码和二维码将立即失效。</p>}
        {showQr && <div className="community-invite-card">
          <img src={qrUrl} alt="群邀请二维码" />
          <p>扫码或输入邀请码 <b>{code.code}</b> 加入</p>
          <div>
            <button type="button" onClick={() => copy(code.code, "邀请码已复制")}>复制邀请码</button>
            <button type="button" onClick={() => copy(code.join_url, "邀请链接已复制")}>复制链接</button>
            <a href={qrUrl} download={`Tiros-群邀请-${code.code}.gif`}>保存二维码</a>
          </div>
        </div>}
      </article>}
      {code?.can_revoke && (history.data?.filter((item) => item.code !== code.code).length ?? 0) > 0 && <>
        <h2>历史邀请码</h2>
        {history.data?.filter((item) => item.code !== code.code).map((item) => <article className="invite-code-card past" key={item.code}>
          <div className="invite-code-value"><b>{item.code}</b><span className="invite-status">{codeStatus[item.status]}</span></div>
          <dl>
            <div><dt>已使用次数</dt><dd>{item.used_count} / {item.max_uses} 次</dd></div>
            <div><dt>{item.retired_at ? "失效时间" : "到期时间"}</dt><dd>{new Date(item.retired_at ?? item.expires_at).toLocaleDateString("zh-CN")}</dd></div>
          </dl>
        </article>)}
      </>}
      {community.data?.my_can_invite && community.data.join_policy === "REQUEST_APPROVAL" && <div className="invite-legacy">
        <h2>需审核的邀请链接</h2>
        <p className="invite-note">本群开启了入群审核。通过下面的长链接申请入群，仍需管理员批准。</p>
        {linkToken ? <div className="community-invite-card"><p>邀请链接：<code>{linkUrl}</code></p><img src={linkQr} alt="群邀请链接二维码" /><div><button type="button" onClick={() => copy(linkUrl, "邀请链接已复制")}>复制链接</button><a href={linkQr} download="Tiros-群邀请二维码.gif">保存二维码</a></div></div>
          : <button type="button" className="plain" disabled={link.isPending} onClick={() => void link.mutateAsync()}>生成邀请链接</button>}
      </div>}
      {problem && <p className="problem" role="status">{problem}</p>}
    </section>
  </>
}

// 界面2 邀请你加入群聊: opened from a typed code, a scanned QR or FRONTEND_HOST/join/<code>.
export function InviteCodePage({ owner, code, go, back }: {
  owner: string; code?: string; go: Nav; back: () => void
}) {
  const cache = useQueryClient()
  const [input, setInput] = useState("")
  const [problem, setProblem] = useState("")
  const preview = useQuery({
    queryKey: ["invite-code-preview", owner, code], enabled: !!code, retry: false,
    queryFn: async () => {
      const result = await CommunitiesService.getInviteCodePreview<false>({ path: { code: code! }, throwOnError: false })
      if (result.error) throw Error(problemDetail(result.error, "邀请码不可用"))
      return result.data
    },
  })
  const join = useMutation({
    mutationFn: async () => {
      const saved = sessionStorage.getItem("tiros.inviteCodeAttempt")
      const previous = saved ? JSON.parse(saved) as { code: string; key: string } : null
      const key = previous && previous.code === code ? previous.key : newMobileId()
      sessionStorage.setItem("tiros.inviteCodeAttempt", JSON.stringify({ code, key }))
      return (await CommunitiesService.postJoinWithInviteCode({
        path: { code: code! }, headers: { "Idempotency-Key": key },
      })).data
    },
    onSuccess: async (joined) => {
      sessionStorage.removeItem("tiros.inviteCodeAttempt")
      cache.setQueryData(["community-join-message", owner, joined.community_id], joined.message)
      await cache.invalidateQueries({ queryKey: ["communities", owner] })
      go("community-chat", joined.community_id, true)
    },
    onError: (error) => setProblem(problemDetail(error, "加入失败，请稍后重试。")),
  })
  const group = preview.data
  return <>
    <Top title="邀请你加入群聊" back={back} />
    <section className="ti-scroll invite-join">
      {!code && <form className="invite-code-entry" onSubmit={(event) => {
        event.preventDefault()
        const typed = inviteCodeFromInput(input)
        if (typed) { setProblem(""); go("invite-code", typed, true) }
        else setProblem("请输入 6 位邀请码")
      }}>
        <label className="field-label">输入邀请码
          <input autoComplete="off" autoCapitalize="characters" value={input} maxLength={64}
            onChange={(event) => setInput(event.target.value)} placeholder="请输入群聊邀请码" />
        </label>
        <button type="submit" className="primary" disabled={!input.trim()}>确认</button>
      </form>}
      {preview.isLoading && <p className="empty-note">正在读取邀请…</p>}
      {preview.isError && <div className="invite-join-card">
        <p className="problem" role="status">{preview.error.message}</p>
        <button type="button" className="plain" onClick={() => go("invite-code", undefined, true)}>重新输入邀请码</button>
      </div>}
      {group && <>
        <div className="invite-join-card">
          <Avatar name={group.community_name} color={2} large />
          <h1>{group.community_name}</h1>
          <dl>
            <div><dt>群主</dt><dd>{group.owner_name || "未公开"}</dd></div>
            <div><dt>成员</dt><dd>{group.member_count} 人</dd></div>
            <div><dt>简介</dt><dd>{group.community_description || "暂无简介"}</dd></div>
          </dl>
        </div>
        {group.already_member ? <>
          <p className="invite-joined" role="status">你已在该群聊中</p>
          <button type="button" className="primary" onClick={() => go("community-chat", group.community_id, true)}>进入群聊</button>
        </> : <button type="button" className="primary" disabled={join.isPending} onClick={() => void join.mutateAsync()}>
          {join.isPending ? "正在加入…" : "确认加入"}</button>}
      </>}
      {problem && <p className="problem" role="alert">{problem}</p>}
    </section>
  </>
}
