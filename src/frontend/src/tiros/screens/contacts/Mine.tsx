/* 我 (the fourth tab): my profile header (avatar, name, Tiros 号, 一句话介绍, 关注 / 粉丝 / 互相关注 counts, 编辑资料),
   then 我的帖子 (me), 收藏, 我的 Tiro (agent), 会员 (plan), 设置 and 帮助中心. The bell (top right, red dot while
   something is unread) opens 通知. 12-12: 联系人 = 互相关注, so there is no contact list or 加联系人 any more. */
import { useMyPlan } from "../../api/billing"
import { useFollowSummary, useMe, useMyProfile } from "../../api/me"
import { Av, Circle, NRow, RootHdr } from "../../core/kit"
import { useNav } from "../../core/nav"
import "./people.css"

const fmtN = (n: number | undefined) =>
  n == null ? "–" : n >= 10000 ? `${(n / 10000).toFixed(1)}万` : String(n)

export function MineScreen() {
  const me = useMe()
  const nav = useNav()
  const prof = useMyProfile()
  const fol = useFollowSummary(me.id)
  const plan = useMyPlan()
  const headline = prof.data?.headline?.trim()
  const go = (n: string, p?: Record<string, unknown>, id?: string) => () =>
    void nav.push({ n, ...(id ? { id } : {}), ...(p ? { p } : {}) })
  const follows = (which: "following" | "followers" | "mutual") =>
    go("follows", { which, name: me.name, handle: me.handle }, me.id)

  return (
    <>
      <RootHdr
        center={<span className="mine-sp" aria-hidden="true" />}
        right={
          <span className="mine-hr">
            <Circle icon="qr" label="我的二维码" onClick={go("qr")} />
          </span>
        }
      />
      <div className="scroll set-scroll mine-scroll" id="pg-mine">
        <section className="mine-head">
          <button
            type="button"
            className="mine-who press"
            aria-label={`${me.name}，个人主页`}
            onClick={go("me")}
          >
            <Av name={me.name} src={me.avatarUrl} cls="lg" self />
            <span className="mine-id">
              <b>{me.name}</b>
              {me.handle ? (
                <small className="mine-handle">Tiros 号 {me.handle}</small>
              ) : null}
              <span className={`mine-hl${headline ? "" : " ph"}`}>
                {headline || "还没有一句话介绍"}
              </span>
            </span>
          </button>
          <div className="mine-bar">
            <div className="fol">
              <button
                type="button"
                className="press"
                onClick={follows("following")}
              >
                <b>{fmtN(fol.data?.following_count)}</b>
                <span>关注</span>
              </button>
              <button
                type="button"
                className="press"
                onClick={follows("followers")}
              >
                <b>{fmtN(fol.data?.followers_count)}</b>
                <span>粉丝</span>
              </button>
              <button
                type="button"
                className="press"
                id="mine-mutual"
                onClick={follows("mutual")}
              >
                <b>
                  {fmtN(
                    (fol.data as { mutual_count?: number } | undefined)
                      ?.mutual_count,
                  )}
                </b>
                <span>互相关注</span>
              </button>
            </div>
            <button
              type="button"
              className="btn line sm"
              onClick={go("editme")}
            >
              编辑资料
            </button>
          </div>
        </section>
        <div className="glist set icons">
          <NRow icon="grid" t="我的帖子" onClick={go("me")} />
          <NRow icon="bookmark" t="收藏" onClick={go("saved")} />
        </div>
        <div className="glist set icons">
          <NRow
            icon="star4"
            t="我的 Tiro"
            sub="形象、人设和记忆"
            onClick={go("agent")}
          />
          <NRow
            icon="crown"
            t="会员"
            val={plan.data?.plan_name ?? ""}
            onClick={go("plan")}
            cls="mine-plan"
          />
        </div>
        <div className="glist set icons">
          <NRow icon="gear" t="设置" onClick={go("settings")} />
          <NRow icon="help" t="帮助中心" onClick={go("help")} />
        </div>
      </div>
    </>
  )
}
