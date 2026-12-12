import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Star } from "lucide-react"
import { FollowsService, PersonaService } from "@/client"
import { Avatar, Top } from "./Controls"
import { BoardDetails } from "./Persona"
import { boards, boardSummary, insightGroups } from "./personaCards"
import { problemDetail } from "./problem"
import type { Nav } from "./Social"

// 别人的主页：内容由 /users/{id}/page 按关系过滤（陌生人只有代表标签、已公开的画像）。
export function PersonPage({ owner, id, back, go }: { owner: string; id: string; back: () => void; go: Nav }) {
  const page = useQuery({
    queryKey: ["person-page", owner, id], retry: false,
    queryFn: async () => {
      const result = await PersonaService.getPersonPage<false>({ path: { user_id: id }, throwOnError: false })
      if (result.error) throw Error(problemDetail(result.error, "这个主页暂时无法查看。"))
      return result.data
    },
  })
  const person = page.data
  const queryClient = useQueryClient()
  const follows = useQuery({
    queryKey: ["follow-summary", owner, id], retry: false,
    enabled: !!person && !person.is_self,
    queryFn: async () => (await FollowsService.followsSummary({ path: { user_id: id } })).data,
  })
  const toggleFollow = useMutation({
    mutationFn: async (on: boolean) => {
      if (on) await FollowsService.follow({ path: { user_id: id } })
      else await FollowsService.unfollow({ path: { user_id: id } })
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["follow-summary", owner, id] }),
  })
  const summary = follows.data
  const others = person ? person.tags.filter((tag) => !person.featured_tags.includes(tag)) : []
  const filled = person?.cards ? boards.filter((board) => boardSummary(person.cards, board.id)) : []
  return <>
    <Top title={person?.full_name || "个人主页"} back={back} />
    <section className="ti-scroll contact-profile person-page">
      {page.isLoading && <p className="empty-note">正在读取主页…</p>}
      {page.isError && <p className="problem" role="status">{page.error.message}</p>}
      {person && <>
        <Avatar name={person.full_name || "?"} color={1} large />
        <h1>{person.full_name || "Tiros 用户"}</h1>
        {person.featured_tags.length > 0 && <div className="persona-tags centered">{person.featured_tags.map((tag) =>
          <span key={tag} className="featured"><Star size={11} />{tag}</span>)}</div>}
        {person.is_self && <button type="button" className="primary" onClick={() => go("me")}>这是你的主页，去编辑</button>}
        {summary && <div className="follow-bar">
          <span>{summary.followers_count} 人关注 · 关注了 {summary.following_count} 人</span>
          <button type="button" className={summary.i_follow ? "" : "primary"} disabled={toggleFollow.isPending}
            onClick={() => toggleFollow.mutate(!summary.i_follow)}>
            {summary.mutual ? "已互相关注" : summary.i_follow ? "已关注" : summary.follows_me ? "回关" : "关注"}
          </button>
        </div>}
        {person.empty_hint && <p className="empty-note">{person.empty_hint}</p>}
        {others.length > 0 && <section className="persona-section">
          <div className="persona-head"><h2>标签</h2></div>
          <div className="persona-tags">{others.map((tag) => <span key={tag}>{tag}</span>)}</div>
        </section>}
        {person.insights.length > 0 && <section className="persona-section persona-insights">
          <div className="persona-head"><h2>Tiros 眼中的 ta</h2></div>
          {insightGroups.map(({ category, title }) => {
            const group = person.insights.filter((item) => item.category === category)
            return group.length > 0 && <div key={category}>
              <h3>{title}</h3>
              <ul className="persona-insight-list">{group.map((item) => <li key={item.id}><p>{item.text}</p></li>)}</ul>
            </div>
          })}
        </section>}
        {filled.map((board) => <section className="persona-section" key={board.id}>
          <div className="persona-head"><h2>{board.title}</h2></div>
          <BoardDetails cards={person.cards} board={board.id} hideEmpty />
        </section>)}
      </>}
    </section>
  </>
}
