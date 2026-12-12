/* 会员 (我 → 会员) and 群套餐 (群 → 管理 → 群套餐, route p.cid): what each plan gives, the current plan, 兑换码 and
   「开通」. Online payment is not switched on yet: 开通 asks the server, and on PAYMENT_NOT_CONFIGURED says so and
   offers 兑换码 or contacting us. Numbers come from GET /billing/plans (backend app/billing/plans.py). */
import { useQueryClient } from "@tanstack/react-query"
import { useRef, useState } from "react"
import {
  bk,
  checkout,
  exportMembers,
  fmtDay,
  type Plans,
  redeem,
  useGroupPlan,
  useMyPlan,
  usePlans,
  yuan,
} from "../../api/billing"
import { ErrorBlank, errorText, Loading, NavBar, NRow } from "../../core/kit"
import { openAlert, toast } from "../../core/layers"
import type { Route } from "../../core/nav"
import "./plan.css"

const CONTACT_TEXT =
  "可以在「设置 → 帮助中心 → 联系我们」找到我们，说明要开通哪个套餐，我们会人工帮你开通。"

function comingSoon(focusCode: () => void) {
  openAlert(
    "在线支付即将开通",
    "微信支付和支付宝正在申请中。现在可以用兑换码开通，或联系我们人工开通。",
    [
      { label: "联系我们", onClick: () => toast(CONTACT_TEXT) },
      { label: "输入兑换码", style: "primary", onClick: focusCode },
    ],
  )
}

function Redeem({ cid, onDone }: { cid?: string; onDone: () => void }) {
  const [v, setV] = useState("")
  const [busy, setBusy] = useState(false)
  const ref = useRef<HTMLInputElement>(null)
  const go = async () => {
    if (!v.trim() || busy) return
    setBusy(true)
    try {
      const e = await redeem(v.trim(), cid)
      toast(`已开通${e.plan_name}，到${fmtDay(e.ends_at)}`, "check")
      setV("")
      onDone()
    } catch (e) {
      toast(errorText(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="pl-redeem" id="pl-redeem">
      <input
        ref={ref}
        className="input mono-s"
        value={v}
        placeholder="输入 6 位兑换码"
        aria-label="兑换码"
        autoComplete="off"
        autoCapitalize="characters"
        maxLength={40}
        onChange={(e) => setV(e.target.value.toUpperCase())}
        onKeyDown={(e) => {
          if (e.key === "Enter") void go()
        }}
      />
      <button
        type="button"
        className="btn primary"
        disabled={!v.trim()}
        onClick={() => void go()}
      >
        兑换
      </button>
    </div>
  )
}

const focusRedeem = () => {
  const el = document.querySelector<HTMLInputElement>("#pl-redeem input")
  el?.scrollIntoView({ block: "center", behavior: "smooth" })
  window.setTimeout(() => el?.focus({ preventScroll: true }), 300)
}

async function buy(sku: string, cid?: string) {
  try {
    if (!(await checkout(sku, cid))) comingSoon(focusRedeem)
  } catch (e) {
    toast(errorText(e))
  }
}

function Compare({ p }: { p: Plans }) {
  const rows: [string, (l: Plans["free"]) => string][] = [
    ["每天和 Tiro 对话", (l) => `${l.agent_runs_per_day} 次`],
    ["群里 @Tiro 回复", (l) => `${l.group_tiro_replies_per_day} 次/天`],
    ["同时进行中的需求", (l) => `${l.open_needs} 个`],
    ["一次找人给出", (l) => `${l.people_results} 位`],
    ["收藏表情", (l) => `${l.stickers} 个`],
  ]
  return (
    <table className="pl-cmp">
      <thead>
        <tr>
          <th />
          <th>免费版</th>
          <th className="plus">Tiro Plus</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(([t, f]) => (
          <tr key={t}>
            <th scope="row">{t}</th>
            <td>{f(p.free)}</td>
            <td className="plus">{f(p.plus)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

const ORG_COPY: Record<string, { price: string; lines: string[] }> = {
  club: {
    price: "学期",
    lines: [
      "群人数上限提高到 {n} 人",
      "群里 @Tiro 回复和总结不占成员自己的次数",
      "公告、@所有人等管理工具",
      "导出成员名单（名字、Tiros 号、身份、入群时间）",
    ],
  },
  event: {
    price: "场",
    lines: [
      "社团版的全部功能，群人数上限 {n} 人",
      "报名组队频道：参赛者互相找队友",
      "主办方群发通知",
      "组队情况统计",
    ],
  },
}

function OrgPlans({
  p,
  cid,
  canBuy,
  owned = [],
}: {
  p: Plans
  cid?: string
  canBuy: boolean
  owned?: string[]
}) {
  return (
    <>
      {p.community_plans.map((o) => {
        const prod = p.products.find((x) => x.plan === o.plan)
        const copy = ORG_COPY[o.plan]
        if (!prod || !copy) return null
        return (
          <section className="pl-card" key={o.plan} data-plan={o.plan}>
            <header>
              <b>{o.name}</b>
              <span className="pl-price">
                ¥{yuan(prod.price_fen)}
                <small>/{copy.price}</small>
              </span>
            </header>
            <ul>
              {copy.lines.map((l) => (
                <li key={l}>{l.replace("{n}", String(o.max_members))}</li>
              ))}
            </ul>
            {canBuy ? (
              <button
                type="button"
                className="btn tinted block"
                onClick={() => void buy(prod.sku, cid)}
              >
                {owned.includes(o.plan) ? "续费" : "开通"}
                {o.name}
              </button>
            ) : null}
          </section>
        )
      })}
    </>
  )
}

/* ---------------- 会员 (personal) ---------------- */
export function PlanScreen({ r }: { r: Route }) {
  const cid = (r.p as { cid?: string } | undefined)?.cid
  return cid ? <GroupPlanScreen cid={cid} /> : <MyPlanScreen />
}

function MyPlanScreen() {
  const qc = useQueryClient()
  const plans = usePlans()
  const mine = useMyPlan()
  if (plans.isError || mine.isError)
    return (
      <>
        <NavBar t="会员" />
        <ErrorBlank
          error={plans.error ?? mine.error}
          retry={() => {
            void plans.refetch()
            void mine.refetch()
          }}
        />
      </>
    )
  if (!plans.data || !mine.data)
    return (
      <>
        <NavBar t="会员" />
        <Loading />
      </>
    )
  const p = plans.data
  const m = mine.data
  const plus = m.plan === "plus"
  const month = p.products.find((x) => x.sku === "plus_month")
  const year = p.products.find((x) => x.sku === "plus_year")
  return (
    <>
      <NavBar t="会员" />
      <div className="scroll set-scroll pl-scroll" id="pg-plan">
        <section className={`pl-now${plus ? " on" : ""}`}>
          <small>当前</small>
          <b>{m.plan_name}</b>
          <span>
            {plus
              ? `有效期到 ${fmtDay(m.ends_at)}`
              : `今天已和 Tiro 对话 ${m.usage.agent_runs} / ${m.limits.agent_runs_per_day} 次`}
          </span>
        </section>

        <div className="cap">免费版和 Tiro Plus</div>
        <Compare p={p} />

        <div className="pl-buy">
          {month ? (
            <button
              type="button"
              className="pl-opt press"
              onClick={() => void buy(month.sku)}
            >
              <b>月卡</b>
              <span>
                ¥{yuan(month.price_fen)}
                <small>/月</small>
              </span>
            </button>
          ) : null}
          {year && month ? (
            <button
              type="button"
              className="pl-opt press best"
              onClick={() => void buy(year.sku)}
            >
              <b>年卡</b>
              <span>
                ¥{yuan(year.price_fen)}
                <small>/年</small>
              </span>
              <em>省 ¥{yuan(month.price_fen * 12 - year.price_fen)}</em>
            </button>
          ) : null}
        </div>
        <p className="foot">
          {plus ? "续费会接在当前有效期后面。" : "点上面的价格开通。"}
          在线支付还在申请中，现在可以用兑换码，或联系我们人工开通。
        </p>

        <div className="cap">兑换码</div>
        <Redeem onDone={() => void qc.invalidateQueries({ queryKey: bk.me })} />

        <div className="cap">社团和比赛主办方</div>
        <OrgPlans p={p} canBuy={false} />
        <p className="foot">
          群主或管理员在群里的「管理 → 群套餐」开通，整个群都能用。
        </p>
      </div>
    </>
  )
}

/* ---------------- 群套餐 ---------------- */
function GroupPlanScreen({ cid }: { cid: string }) {
  const qc = useQueryClient()
  const plans = usePlans()
  const g = useGroupPlan(cid)
  const [busy, setBusy] = useState(false)
  if (plans.isError || g.isError)
    return (
      <>
        <NavBar t="群套餐" />
        <ErrorBlank
          error={plans.error ?? g.error}
          retry={() => {
            void plans.refetch()
            void g.refetch()
          }}
        />
      </>
    )
  if (!plans.data || !g.data)
    return (
      <>
        <NavBar t="群套餐" />
        <Loading />
      </>
    )
  const p = plans.data
  const d = g.data
  const active = d.plans[0]
  const can = (f: string) => d.features.includes(f)
  return (
    <>
      <NavBar t="群套餐" />
      <div className="scroll set-scroll pl-scroll" id="pg-gplan">
        <section className={`pl-now${active ? " on" : ""}`}>
          <small>当前</small>
          <b>{d.plans.map((e) => e.plan_name).join("、") || "免费群"}</b>
          <span>
            {active
              ? `有效期到 ${fmtDay(active.ends_at)} · 成员 ${d.member_count} / ${d.max_members}`
              : `成员 ${d.member_count} / ${d.max_members}（${p.free_group_max_members} 人内免费畅用 AI 找人、机器人技能与飞书直连，无需升级）`}
          </span>
        </section>
        {can("member_export") && d.can_manage ? (
          <div className="glist set icons">
            <NRow
              icon="download"
              t="导出成员名单"
              sub="表格文件，可用 Excel 或 WPS 打开"
              onClick={async () => {
                if (busy) return
                setBusy(true)
                try {
                  await exportMembers(cid, "")
                } catch (e) {
                  toast(errorText(e))
                } finally {
                  setBusy(false)
                }
              }}
            />
          </div>
        ) : null}
        <div className="cap">套餐</div>
        <OrgPlans
          p={p}
          cid={cid}
          canBuy={d.can_manage}
          owned={d.plans.map((e) => e.plan)}
        />
        {d.can_manage ? (
          <>
            <div className="cap">兑换码</div>
            <Redeem
              cid={cid}
              onDone={() =>
                void qc.invalidateQueries({ queryKey: bk.group(cid) })
              }
            />
            <p className="foot">
              需要超过 {p.free_group_max_members} 人大群时可用 6 位兑换码一键扩容。套餐到期未续费时，群聊与已有成员完全保留、AI 与飞书技能照常使用，仅暂停超额新成员加入及组织扩展工具。
            </p>
          </>
        ) : (
          <p className="foot">群主或管理员可以开通。</p>
        )}
      </div>
    </>
  )
}
