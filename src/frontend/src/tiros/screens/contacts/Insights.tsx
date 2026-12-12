/* 「Tiros 眼中的你」 ({n:"insights"}): AI-generated lines about me from my conversations with Tiros, laid out like the
   memory page. New lines wait here (only I can see them) until I choose who can see each one; I can reword or delete. */
import { useQueryClient } from "@tanstack/react-query"
import { PersonaService, type ProfileInsightPublic } from "@/client"
import { ifMatch } from "../../api/base"
import { useMe } from "../../api/me"
import { Blank, ErrorBlank, Loading, NavBar } from "../../core/kit"
import { openActions, openAlert, openPrompt, toast } from "../../core/layers"
import { useNav } from "../../core/nav"
import { usePreference } from "../tiros/data"
import "./people.css"
import {
  ensurePublishConsent,
  errText,
  INSIGHT_GROUPS,
  pk,
  useMyInsights,
  VIS_NAME,
} from "./people"

type Vis = ProfileInsightPublic["visibility"]
const CAT_NAME: Record<string, string> = Object.fromEntries(INSIGHT_GROUPS)

export function InsightsScreen() {
  const me = useMe()
  const nav = useNav()
  const qc = useQueryClient()
  const ins = useMyInsights()
  const pref = usePreference()
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: pk.insights })
    void qc.invalidateQueries({ queryKey: pk.page(me.id) })
  }

  const decide = async (it: ProfileInsightPublic, visibility: Vis) => {
    if (visibility !== "PRIVATE" && !(await ensurePublishConsent("insight")))
      return
    try {
      await PersonaService.postDecideInsight({
        path: { insight_id: it.id },
        headers: ifMatch(it.version),
        body: { visibility },
        throwOnError: true,
      })
      toast(
        visibility === "PUBLIC"
          ? "已公开"
          : visibility === "CONTACTS"
            ? "仅联系人可见"
            : "仅自己可见",
        "check",
      )
    } catch (e) {
      toast(errText(e))
    }
    refresh()
  }
  const reword = async (it: ProfileInsightPublic) => {
    const v = await openPrompt({
      title: "修改描述",
      value: it.text,
      max: 20,
      hint: "20 字以内。只写做事风格或兴趣方向，不写健康、感情、家庭经济等私人信息。",
      validate: (x) => (x ? null : "描述不能为空"),
    })
    if (v == null || v === it.text) return
    try {
      await PersonaService.patchInsight({
        path: { insight_id: it.id },
        headers: ifMatch(it.version),
        body: { text: v },
        throwOnError: true,
      })
      toast("已修改", "check")
    } catch (e) {
      toast(errText(e))
    }
    refresh()
  }
  const remove = (it: ProfileInsightPublic) =>
    openAlert(
      "删除这条描述？",
      "删除后它不会再显示，Tiro 以后也不会再生成意思相同的描述。",
      [
        { label: "取消" },
        {
          label: "删除",
          style: "danger",
          onClick: async () => {
            try {
              await PersonaService.removeInsight({
                path: { insight_id: it.id },
                throwOnError: true,
              })
              toast("已删除")
            } catch (e) {
              toast(errText(e))
            }
            refresh()
          },
        },
      ],
    )

  const open = (it: ProfileInsightPublic) => {
    if (it.status === "PENDING")
      return openActions(it.text, "确认之后才会展示给其他人。", [
        {
          label: "确认公开",
          style: "primary",
          onClick: () => void decide(it, "PUBLIC"),
        },
        { label: "仅联系人可见", onClick: () => void decide(it, "CONTACTS") },
        { label: "仅自己可见", onClick: () => void decide(it, "PRIVATE") },
        { label: "删除", style: "danger", onClick: () => remove(it) },
      ])
    const opts: [Vis, string][] = [
      ["PUBLIC", "所有人可见"],
      ["CONTACTS", "仅联系人可见"],
      ["PRIVATE", "仅自己可见"],
    ]
    openActions(it.text, `现在：${VIS_NAME[it.visibility]}`, [
      ...opts
        .filter(([v]) => v !== it.visibility)
        .map(([v, label]) => ({
          label: `改为${label}`,
          onClick: () => void decide(it, v),
        })),
      { label: "修改措辞", onClick: () => void reword(it) },
      { label: "删除", style: "danger", onClick: () => remove(it) },
    ])
  }

  const data = ins.data
  const items = data?.items ?? []
  const pending = items.filter((i) => i.status === "PENDING")
  const confirmed = items.filter((i) => i.status !== "PENDING")
  const memoryOff = pref.data && !pref.data.use_memory

  return (
    <>
      <NavBar t="Tiro 眼中的你" s="AI 生成" />
      <div className="scroll set-scroll">
        {ins.isPending ? (
          <Loading />
        ) : ins.isError ? (
          <ErrorBlank error={ins.error} retry={() => void ins.refetch()} />
        ) : (
          <>
            {memoryOff ? (
              <p className="foot">
                你关闭了「Tiro 用记忆帮我找人」，Tiro 不会再生成新的描述。{" "}
                <button
                  type="button"
                  className="link"
                  onClick={() => void nav.push({ n: "perms" })}
                >
                  权限与记忆
                </button>
              </p>
            ) : null}
            {pending.length ? (
              <>
                <div className="cap">
                  待确认<span className="cap-note">确认后才会展示给其他人</span>
                </div>
                <div className="glist mem pending">
                  {pending.map((it) => (
                    <button
                      type="button"
                      className="row press"
                      key={it.id}
                      onClick={() => open(it)}
                    >
                      <span className="tx">
                        <b>{it.text}</b>
                        <small>{CAT_NAME[it.category]}</small>
                      </span>
                      <span className="val">待确认</span>
                    </button>
                  ))}
                </div>
              </>
            ) : null}
            {INSIGHT_GROUPS.map(([cat, title]) => {
              const xs = confirmed.filter((i) => i.category === cat)
              return xs.length ? (
                <div key={cat}>
                  <div className="cap">{title}</div>
                  <div className="glist mem">
                    {xs.map((it) => (
                      <button
                        type="button"
                        className="row press"
                        key={it.id}
                        onClick={() => open(it)}
                      >
                        <span className="tx">
                          <b>{it.text}</b>
                        </span>
                        <span className="val">{VIS_NAME[it.visibility]}</span>
                      </button>
                    ))}
                  </div>
                </div>
              ) : null
            })}
            {!items.length ? (
              <Blank title="还没有内容">
                {data?.hint ?? "再多聊几次，Tiro 会更了解你"}
                {data && data.messages_needed > 0
                  ? `（还需要大约 ${data.messages_needed} 条消息）`
                  : ""}
              </Blank>
            ) : null}
            <p className="foot pp-lead">
              这些描述由 AI 根据你和 Tiro
              的对话整理，可能不准确。每条都由你决定谁能看到，也可以修改或删除。
            </p>
          </>
        )}
      </div>
    </>
  )
}
