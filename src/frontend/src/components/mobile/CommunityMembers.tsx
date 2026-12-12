import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useDeferredValue, useState } from "react"
import { CommunitiesService, ContactsService } from "@/client"
import { AuthorizedImage } from "./AuthorizedImage"
import { Avatar, Top } from "./Controls"
import type { Nav } from "./Social"
import { FEATURES } from "./features"

const roleName = { OWNER: "群主", MODERATOR: "管理员", MEMBER: "成员" }

export function CommunityMembersPage({ owner, id, back, go }: {
  owner: string; id: string; back: () => void; go: Nav
}) {
  const cache = useQueryClient()
  const [query, setQuery] = useState("")
  const [problem, setProblem] = useState("")
  const search = useDeferredValue(query.trim())
  const community = useQuery({
    queryKey: ["community", owner, id],
    queryFn: async () => (await CommunitiesService.getCommunity({ path: { community_id: id } })).data,
  })
  const members = useInfiniteQuery({
    queryKey: ["community-directory", owner, id, search],
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam }) => (await CommunitiesService.getCommunityDirectory({
      path: { community_id: id }, query: { q: search || undefined, cursor: pageParam, limit: 50 },
    })).data,
    getNextPageParam: (page) => page.next_cursor ?? undefined,
  })
  const role = useMutation({
    mutationFn: async ({ userId, nextRole }: { userId: string; nextRole: "MEMBER" | "MODERATOR" }) =>
      CommunitiesService.patchCommunityMember({ path: { community_id: id, user_id: userId },
        body: { role: nextRole } }),
    onSuccess: async () => { setProblem(""); await cache.invalidateQueries({ queryKey: ["community-directory", owner, id] }) },
    onError: () => setProblem("角色修改失败，请刷新后重试。"),
  })
  const ban = useMutation({
    mutationFn: async (userId: string) => CommunitiesService.postBanCommunityMember({
      path: { community_id: id, user_id: userId },
    }),
    onSuccess: async () => { setProblem(""); await cache.invalidateQueries({ queryKey: ["community-directory", owner, id] }) },
    onError: () => setProblem("移除成员失败，请刷新后重试。"),
  })
  const add = useMutation({
    mutationFn: async (handle: string) => ContactsService.postContactRequest({ body: { handle } }),
    onSuccess: () => setProblem("联系人申请已发出，等待对方确认。"),
    onError: () => setProblem("无法发送申请，可能已申请或已添加。"),
  })
  const rows = members.data?.pages.flatMap((page) => page.items) ?? []
  return <>
    <Top title={`${community.data?.name ?? "群聊"} · 成员`} back={back}
      right={community.data && <button type="button" onClick={() => go("community-invite", id)}>邀请</button>} />
    <section className="ti-scroll community-panel">
      <label>搜索成员<input value={query} onChange={(event) => setQuery(event.target.value)}
        placeholder="群内昵称、公开姓名或 handle" /></label>
      {community.isError || members.isError ? <p role="status">成员读取失败。
        <button onClick={() => { void community.refetch(); void members.refetch() }}>重试</button></p> : null}
      {rows.map((member) => <div className="contact-row community-member-row" key={member.user_id}>
        {member.avatar_media_id ? <AuthorizedImage id={member.avatar_media_id} alt={member.display_name} />
          : <Avatar name={member.display_name} color={1} />}
        <span><b>{member.display_name}{member.user_id === owner ? " · 我" : ""}</b>
          <small>{roleName[member.role]}{member.handle ? ` · @${member.handle}` : ""}</small></span>
        {member.user_id !== owner && <button type="button" onClick={() => go("person", member.user_id)}>主页</button>}
        {FEATURES.contactRequests && member.user_id !== owner && member.handle && <button disabled={add.isPending}
          onClick={() => void add.mutateAsync(member.handle!)}>添加</button>}
        {community.data?.my_role === "OWNER" && member.role !== "OWNER" && <button
          disabled={role.isPending} onClick={() => void role.mutateAsync({ userId: member.user_id,
            nextRole: member.role === "MODERATOR" ? "MEMBER" : "MODERATOR" })}>
          {member.role === "MODERATOR" ? "取消管理员" : "设为管理员"}</button>}
        {community.data && member.user_id !== owner && member.role !== "OWNER" &&
          (community.data.my_role === "OWNER" || (community.data.my_role === "MODERATOR" && member.role === "MEMBER")) &&
          <button disabled={ban.isPending} onClick={() => {
            if (window.confirm(`移除并禁止 ${member.display_name} 重新加入？`)) void ban.mutateAsync(member.user_id)
          }}>移除</button>}
      </div>)}
      {!members.isLoading && rows.length === 0 && <p>没有找到成员。</p>}
      {members.hasNextPage && <button disabled={members.isFetchingNextPage}
        onClick={() => void members.fetchNextPage()}>加载更多</button>}
      {problem && <p role="status">{problem}</p>}
    </section>
  </>
}
