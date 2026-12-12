import { useQuery } from "@tanstack/react-query"
import { Bot, MessageCircle } from "lucide-react"
import { MarketplaceService } from "@/client"
import { Top } from "./Controls"
import { SharedPaThread } from "./SharedPaThread"

export function useCandidateChat(
  owner: string,
  candidateId: string,
  enabled = true,
) {
  return useQuery({
    queryKey: ["candidate-chat", owner, candidateId],
    enabled,
    queryFn: async () =>
      (
        await MarketplaceService.getCandidateChat({
          path: { candidate_id: candidateId },
        })
      ).data,
  })
}

export function CandidateChatChoices({
  active,
  openPerson,
  openPa,
}: {
  active?: "person" | "pa"
  openPerson?: () => void
  openPa?: () => void
}) {
  return (
    <div
      className="candidate-chat-choices"
      role="group"
      aria-label="选择聊天对象"
    >
      <button
        type="button"
        aria-pressed={active ? active === "person" : undefined}
        disabled={!openPerson}
        onClick={openPerson}
      >
        <MessageCircle size={15} />
        跟本人聊
      </button>
      <button
        type="button"
        aria-pressed={active ? active === "pa" : undefined}
        disabled={!openPa}
        onClick={openPa}
      >
        <Bot size={16} />跟 PA 聊
      </button>
    </div>
  )
}

export function CandidatePaChat({
  owner,
  id,
  back,
  openPerson,
}: {
  owner: string
  id: string
  back: () => void
  openPerson: () => void
}) {
  const candidate = useCandidateChat(owner, id)
  const shareId = candidate.data?.pa_share_id
  const choices = <CandidateChatChoices active="pa" openPerson={openPerson} />
  if (shareId)
    return (
      <SharedPaThread
        key={shareId}
        shareId={shareId}
        viewer={owner}
        back={back}
        toolbar={choices}
      />
    )
  return (
    <>
      <Top title="候选人的 PA" back={back} />
      {choices}
      {candidate.isPending ? (
        <p className="connection-status" role="status">
          正在打开 PA…
        </p>
      ) : candidate.isError ? (
        <p className="connection-status" role="status">
          暂时无法打开。
          <button className="plain" onClick={() => void candidate.refetch()}>
            重试
          </button>
        </p>
      ) : (
        <p className="connection-status" role="status">
          这位候选人还没有分享 PA 名片。
        </p>
      )}
    </>
  )
}
