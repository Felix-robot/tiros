import { createFileRoute, Link } from "@tanstack/react-router"
import { TirosSurface } from "@/tiros/core/surface"

/* Public PA share pages are off in this release (PA_SHARE_ENABLED=False on the server);
   old links land here instead of an error. */
export const Route = createFileRoute("/pa/$shareId")({
  component: SharedPaClosed,
  head: () => ({
    meta: [
      { title: "Tiros" },
      { name: "robots", content: "noindex, nofollow" },
      { name: "referrer", content: "no-referrer" },
    ],
  }),
})

function SharedPaClosed() {
  return (
    <TirosSurface>
      <section className="login" aria-label="分享已关闭">
        <div className="blank" style={{ margin: "auto 0" }}>
          <b>这个分享链接已关闭</b>
          公开分享页暂时不开放。想和对方联系，可以请对方把群聊邀请码发给你。
          <Link to="/" className="lg-btn ink press" style={{ marginTop: 22 }}>
            打开 Tiros
          </Link>
        </div>
      </section>
    </TirosSurface>
  )
}
