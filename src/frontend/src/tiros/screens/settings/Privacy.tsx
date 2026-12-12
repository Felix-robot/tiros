/* 隐私 (V9 privacy) and 屏蔽名单 (V9 blocked). The page settings live on the public profile (PUT /profiles/me/public),
   the rest on PUT /privacy/me; both with If-Match. Options follow the integration notes: no 同校, no 好友.
   While the page is 仅自己 the server keeps the search, recommendation and reply-history settings but hides them;
   making the page public again brings them back. */
import { useQuery, useQueryClient } from "@tanstack/react-query"
import {
  MarketplaceService,
  PrivacyService,
  type PrivacySettingsUpdate,
  type PrivacySettingsView,
} from "@/client"
import { ifMatch } from "../../api/base"
import { qk, useMyProfile } from "../../api/me"
import {
  Av,
  Blank,
  ErrorBlank,
  Loading,
  NavBar,
  NRow,
  TRow,
} from "../../core/kit"
import { openAlert, openPicker, toast } from "../../core/layers"
import { useNav } from "../../core/nav"
import {
  ensurePublishConsent,
  errText,
  pk,
  putPublicProfile,
  refreshRelations,
  statusOf,
  useBlocks,
} from "../contacts/people"
import "./settings.css"

type FollowVis = PrivacySettingsView["follows_visibility"]
/* 发送已读回执 (newer than the generated client) */
type Privacy = PrivacySettingsView & { read_receipts?: boolean }
type PrivacyPatch = Partial<PrivacySettingsUpdate> & { read_receipts?: boolean }
const PAGE_OPTS: [string, string][] = [
  ["PUBLIC", "所有人"],
  ["PRIVATE", "仅自己"],
]
const FIND_OPTS: [string, string][] = [
  ["yes", "所有人"],
  ["no", "不允许"],
]
const FOLLOW_OPTS: [FollowVis, string][] = [
  ["ALL", "所有人"],
  ["MUTUAL", "互相关注的人"],
  ["SELF", "仅自己"],
]
const label = (opts: [string, string][], v: string) =>
  (opts.find((o) => o[0] === v) ?? opts[0])[1]

export function usePrivacy() {
  return useQuery({
    queryKey: pk.privacy,
    queryFn: async () =>
      (await PrivacyService.getMyPrivacy({ throwOnError: true })).data,
  })
}

export function PrivacyScreen() {
  const nav = useNav()
  const qc = useQueryClient()
  const priv = usePrivacy()
  const prof = useMyProfile()
  const blocks = useBlocks()
  const p = prof.data ?? null
  const v = priv.data as Privacy | undefined

  const savePrivacy = async (patch: PrivacyPatch) => {
    if (!v) return null
    try {
      const body: PrivacySettingsUpdate = {
        tiros_recommendable: v.tiros_recommendable,
        invitation_scope: v.invitation_scope,
        follows_visibility: v.follows_visibility,
        ...patch,
      }
      const res = (
        await PrivacyService.putMyPrivacy({
          body,
          headers: ifMatch(v.version),
          throwOnError: true,
        })
      ).data
      qc.setQueryData(pk.privacy, res)
      return res
    } catch (e) {
      if (statusOf(e) === 412 || statusOf(e) === 428)
        void qc.invalidateQueries({ queryKey: pk.privacy })
      toast(errText(e))
      return null
    }
  }
  const saveProfile = async (patch: Parameters<typeof putPublicProfile>[1]) => {
    if (!p) return null
    try {
      const res = await putPublicProfile(p, patch)
      qc.setQueryData(qk.myProfile, res)
      void qc.invalidateQueries({ queryKey: ["tiros", "people", "profile"] })
      return res
    } catch (e) {
      if (statusOf(e) === 412 || statusOf(e) === 428)
        void qc.invalidateQueries({ queryKey: qk.myProfile })
      toast(errText(e))
      return null
    }
  }

  const noPage = () =>
    openAlert(
      "还没有设置主页",
      "先设置 Tiros 号，别人才能打开和搜到你的主页。",
      [
        { label: "以后再说" },
        {
          label: "去设置",
          style: "primary",
          onClick: () => void nav.push({ n: "editme" }),
        },
      ],
    )

  const pickPage = async () => {
    if (!p) return noPage()
    const cur = p.visibility === "PRIVATE" ? "PRIVATE" : "PUBLIC"
    const to = await openPicker(
      "谁可以查看我的主页",
      PAGE_OPTS.map(([id, l]) => ({
        id,
        label: l,
        sub:
          id === "PUBLIC"
            ? "登录 Tiros 的人都能打开你的主页"
            : "只有你能看到，别人也搜不到你",
      })),
      cur,
    )
    if (!to || to === cur) return
    if (to === "PUBLIC") {
      if (!(await ensurePublishConsent("page"))) return
      const res = await saveProfile({ visibility: "PUBLIC" })
      if (res) toast("主页已公开", "check")
    } else {
      const res = await saveProfile({ visibility: "PRIVATE" })
      if (res) toast("主页仅自己可见", "check")
    }
  }

  const pickFind = async () => {
    if (!p) return noPage()
    if (p.visibility === "PRIVATE")
      return openAlert(
        "主页现在仅自己可见",
        "这时别人本来就搜不到你。要让别人搜到你，先把「谁可以查看我的主页」改为「所有人」。",
        [{ label: "好" }],
      )
    const cur = p.search_visible ? "yes" : "no"
    const to = await openPicker(
      "谁可以通过搜索找到我",
      FIND_OPTS.map(([id, l]) => ({
        id,
        label: l,
        sub:
          id === "yes"
            ? "别人可以用名字、Tiros 号和标签搜到你"
            : "别人搜不到你，群里 @Tiro 也不会推荐你",
      })),
      cur,
    )
    if (!to || to === cur) return
    const on = to === "yes"
    await saveProfile({
      search_visible: on,
      recommend_visible: on && !!v?.tiros_recommendable,
    })
  }

  const pickFollows = async () => {
    if (!v) return
    const to = await openPicker(
      "谁能看我的关注列表",
      FOLLOW_OPTS.map(([id, l]) => ({ id, label: l })),
      v.follows_visibility,
      { note: "控制谁能打开你的「正在关注」和「关注者」列表；数量始终显示。" },
    )
    if (!to || to === v.follows_visibility) return
    if (await savePrivacy({ follows_visibility: to }))
      void qc.invalidateQueries({ queryKey: ["tiros", "people", "follows"] })
  }

  /* reciprocal like iMessage: off also hides other people's receipts from you. Flips at once, undone on failure */
  const setReceipts = async (on: boolean) => {
    if (!v) return
    qc.setQueryData<Privacy>(pk.privacy, { ...v, read_receipts: on })
    const res = await savePrivacy({ read_receipts: on })
    if (!res) qc.setQueryData<Privacy>(pk.privacy, v)
    else void qc.invalidateQueries({ queryKey: ["tiros", "msgs", "receipts"] })
  }

  const setRecommend = async (on: boolean) => {
    const res = await savePrivacy({ tiros_recommendable: on })
    if (
      res &&
      p &&
      p.visibility !== "PRIVATE" &&
      p.search_visible &&
      p.recommend_visible !== on
    )
      await saveProfile({ recommend_visible: on })
  }

  if (priv.isPending || prof.isPending)
    return (
      <>
        <NavBar t="隐私" />
        <div className="scroll set-scroll">
          <Loading />
        </div>
      </>
    )
  if (priv.isError || !v)
    return (
      <>
        <NavBar t="隐私" />
        <div className="scroll set-scroll">
          <ErrorBlank error={priv.error} retry={() => void priv.refetch()} />
        </div>
      </>
    )

  const pagePublic = !!p && p.visibility !== "PRIVATE"
  const groupTirosOff = !p || !pagePublic || !p.search_visible
  return (
    <>
      <NavBar t="隐私" />
      <div className="scroll set-scroll">
        <div className="cap">个人主页</div>
        <div className="glist set">
          <NRow
            t="谁可以查看我的主页"
            val={
              p ? label(PAGE_OPTS, pagePublic ? "PUBLIC" : "PRIVATE") : "未设置"
            }
            onClick={() => void pickPage()}
          />
          <NRow
            t="谁可以通过搜索找到我"
            val={pagePublic && p?.search_visible ? "所有人" : "不允许"}
            onClick={() => void pickFind()}
          />
          <NRow
            t="谁可以查看我的关注和关注者"
            val={label(FOLLOW_OPTS, v.follows_visibility)}
            onClick={() => void pickFollows()}
          />
          <TRow
            t="公开主页回复记录"
            sub={
              pagePublic
                ? "关闭时只有你能看到；帖子下的评论本身不受影响"
                : "主页仅自己可见时，回复记录也只有你能看到"
            }
            on={pagePublic && !!p?.reply_history_visible}
            disabled={!pagePublic}
            onChange={(on) => void saveProfile({ reply_history_visible: on })}
          />
        </div>
        <div className="cap">消息</div>
        <div className="glist set">
          <TRow
            t="发送已读回执"
            sub="关闭后，别人看不到你是否已读；你也看不到别人的已读状态"
            on={v.read_receipts !== false}
            onChange={(on) => void setReceipts(on)}
          />
        </div>
        <div className="cap">协作</div>
        <div className="glist set">
          <TRow
            t="接受陌生人的协作邀请"
            sub="关闭后，只有和你在同一个群的人能邀请你"
            on={v.invitation_scope === "ANYONE"}
            onChange={(on) =>
              void savePrivacy({
                invitation_scope: on ? "ANYONE" : "SHARED_COMMUNITIES",
              })
            }
          />
          <TRow
            t="出现在 Tiro 推荐中"
            sub="不想被推荐给别人就关掉：关闭后，Tiro 不会把你推荐给任何人，你也不会出现在找人结果里"
            on={v.tiros_recommendable}
            onChange={(on) => void setRecommend(on)}
          />
        </div>
        {groupTirosOff ? (
          <p className="foot">
            你的主页现在不公开或不允许搜索，群里 @Tiro 不会推荐你。
          </p>
        ) : null}
        <div className="glist set">
          <NRow
            icon="block"
            t="屏蔽名单"
            val={blocks.data?.length ? String(blocks.data.length) : ""}
            onClick={() => void nav.push({ n: "blocked" })}
          />
        </div>
      </div>
    </>
  )
}

export function BlockedScreen() {
  const nav = useNav()
  const qc = useQueryClient()
  const blocks = useBlocks()
  const unblock = async (id: string) => {
    try {
      await MarketplaceService.unblockUser({
        path: { user_id: id },
        throwOnError: true,
      })
      toast("已解除屏蔽", "check")
    } catch (e) {
      toast(errText(e))
    }
    void qc.invalidateQueries({ queryKey: pk.blocks })
    refreshRelations(qc, id)
  }
  const list = blocks.data ?? []
  return (
    <>
      <NavBar t="屏蔽名单" />
      <div className="scroll set-scroll">
        {blocks.isPending ? (
          <Loading />
        ) : blocks.isError ? (
          <ErrorBlank
            error={blocks.error}
            retry={() => void blocks.refetch()}
          />
        ) : list.length ? (
          <div className="glist set">
            {list.map((b) => {
              const name =
                b.display_name || (b.handle ? `@${b.handle}` : "Tiros 用户")
              return (
                <div className="row" key={b.user_id}>
                  <button
                    type="button"
                    className="pcell press"
                    onClick={() =>
                      void nav.push(
                        b.handle
                          ? { n: "person", id: b.handle }
                          : { n: "person", p: { userId: b.user_id } },
                      )
                    }
                  >
                    <Av name={name} id={b.user_id} cls="sm" />
                    <span className="nm">
                      <b>{name}</b>
                      <small>{b.handle ? `@${b.handle}` : "未公开主页"}</small>
                    </span>
                  </button>
                  <button
                    type="button"
                    className="btn line sm"
                    onClick={() => void unblock(b.user_id)}
                  >
                    解除
                  </button>
                </div>
              )
            })}
          </div>
        ) : (
          <Blank title="没有屏蔽任何人">
            屏蔽后，对方看不到你的主页和帖子，也不能给你发消息或关注你。
          </Blank>
        )}
      </div>
    </>
  )
}
