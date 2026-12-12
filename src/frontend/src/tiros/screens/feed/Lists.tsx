/* 话题 (posts with one #topic) and 收藏 (my bookmarks): plain post lists under a title. */
import { Blank, NavBar } from "../../core/kit"
import type { Route } from "../../core/nav"
import { flat, usePostList } from "./api"
import { PostList } from "./PostRow"

export function TopicScreen({ r }: { r: Route }) {
  const slug = (r.id ?? "").toLowerCase()
  const q = usePostList("topic", slug, !!slug)
  const n = flat(q.data).length
  /* the server gives no total: the count shows once the whole list is here */
  const sub = q.isSuccess && !q.hasNextPage ? `${n} 条帖子` : ""
  return (
    <>
      <NavBar t={`#${r.id ?? ""}`} s={sub} />
      <div className="scroll plist">
        <PostList q={q} empty={<div className="blank">没有帖子</div>} />
      </div>
    </>
  )
}

export function SavedScreen() {
  const q = usePostList("saved")
  return (
    <>
      <NavBar t="收藏" />
      <div className="scroll plist">
        <PostList
          q={q}
          empty={
            <Blank title="还没有收藏">
              帖子下方的书签可以收藏。只有你能看到。
            </Blank>
          }
        />
      </div>
    </>
  )
}
