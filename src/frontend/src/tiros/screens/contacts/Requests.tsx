/* 联系人申请: requests waiting for my answer (通过 / 拒绝), then the ones I sent that are still waiting.
   Opened from 新的联系人 at the top of 消息; accepting makes a 私信 conversation (POST /contacts/{id}:accept). */
import { useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import type { ContactPublic } from "@/client"
import { MEDIA_PX, useMediaUrl } from "../../api/base"
import { useMe } from "../../api/me"
import { Av, Blank, ErrorBlank, Loading, NavBar } from "../../core/kit"
import { toast } from "../../core/layers"
import { useNav } from "../../core/nav"
import {
  avatarOf,
  decideContact,
  errText,
  incomingRequests,
  useContactRelations,
} from "./people"

function ReqRow({ c, mine }: { c: ContactPublic; mine: boolean }) {
  const nav = useNav()
  const qc = useQueryClient()
  const [busy, setBusy] = useState(false)
  const avatar = useMediaUrl(avatarOf(c), MEDIA_PX.avatar)
  const name =
    c.peer_name || (c.peer_handle ? `@${c.peer_handle}` : "Tiros 用户")
  const open = () =>
    void nav.push(
      c.peer_handle
        ? { n: "person", id: c.peer_handle }
        : { n: "person", p: { userId: c.peer_id } },
    )
  const decide = async (accept: boolean) => {
    setBusy(true)
    try {
      const v = await decideContact(qc, c, accept)
      if (accept) {
        toast(`已添加 ${name} 为联系人`, "check")
        if (v.conversation_id)
          void nav.push({
            n: "chat",
            id: v.conversation_id,
            p: { kind: "dm", contactId: v.id },
          })
      } else toast("已拒绝")
    } catch (e) {
      toast(errText(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="crow compact cr-row">
      <button type="button" className="pcell press" onClick={open}>
        <Av name={name} id={c.peer_id} src={avatar} />
        <span className="nm">
          <b>{name}</b>
          <small>{mine ? "等待对方通过" : "想加你为联系人"}</small>
        </span>
      </button>
      {mine ? null : (
        <span className="cr-acts">
          <button
            type="button"
            className="btn line sm"
            disabled={busy}
            onClick={() => void decide(false)}
          >
            拒绝
          </button>
          <button
            type="button"
            className="btn primary sm"
            disabled={busy}
            onClick={() => void decide(true)}
          >
            通过
          </button>
        </span>
      )}
    </div>
  )
}

export function ContactRequestsScreen() {
  const me = useMe()
  const q = useContactRelations()
  const incoming = incomingRequests(q.data, me.id)
  const sent = (q.data ?? []).filter(
    (c) => c.status === "PENDING" && c.requester_id === me.id,
  )
  return (
    <>
      <NavBar t="新的联系人" />
      <div className="scroll">
        {q.isPending ? (
          <Loading />
        ) : q.isError ? (
          <ErrorBlank error={q.error} retry={() => void q.refetch()} />
        ) : incoming.length || sent.length ? (
          <>
            {incoming.length ? (
              <div className="list">
                {incoming.map((c) => (
                  <ReqRow key={c.id} c={c} mine={false} />
                ))}
              </div>
            ) : null}
            {sent.length ? (
              <>
                <div className="cap">我发出的</div>
                <div className="list">
                  {sent.map((c) => (
                    <ReqRow key={c.id} c={c} mine />
                  ))}
                </div>
              </>
            ) : null}
          </>
        ) : (
          <Blank title="没有新的联系人申请">
            在 我 › 我的联系人 里搜索对方的名字或 Tiros
            号，打开主页就可以申请添加。
          </Blank>
        )}
      </div>
    </>
  )
}
