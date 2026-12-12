/* 群聊机器人自定义技能 (Skills) 与飞书 / 外部 API 联动（群 → 管理 → 机器人技能与飞书联动）。
   支持四种技能：自定义 AI 提示词 (PROMPT)、飞书群机器人推送 (FEISHU_WEBHOOK)、
   飞书多维表格读写 (FEISHU_BITABLE)、外部 HTTPS JSON / 数据库接口 (HTTP_API)。 */
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import { authFetch } from "../../api/base"
import {
  Blank,
  ErrorBlank,
  Field,
  Loading,
  NavBar,
  NRow,
  TRow,
} from "../../core/kit"
import { openAlert, openPrompt, toast } from "../../core/layers"
import type { Route } from "../../core/nav"
import { useNav } from "../../core/nav"

export interface BotSkill {
  id: string
  community_id: string
  name: string
  trigger: string
  description: string
  skill_type: "PROMPT" | "FEISHU_WEBHOOK" | "FEISHU_BITABLE" | "HTTP_API"
  config_json: Record<string, unknown>
  enabled: boolean
}

interface Preset {
  key: string
  name: string
  trigger: string
  description: string
  skill_type: BotSkill["skill_type"]
  config_json: Record<string, unknown>
}

interface SkillsList {
  can_manage: boolean
  items: BotSkill[]
  presets: Preset[]
}

const TYPE_LABEL: Record<BotSkill["skill_type"], string> = {
  PROMPT: "自定义 AI 技能",
  FEISHU_WEBHOOK: "飞书群机器人推送",
  FEISHU_BITABLE: "飞书多维表格读写",
  HTTP_API: "外部 API / 数据库接口",
}

const skKey = (cid: string) => ["tiros", "bot-skills", cid] as const

async function apiJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await authFetch(path, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  })
  if (res.status === 204) return undefined as T
  const data = (await res.json().catch(() => null)) as
    | { detail?: { message?: string } | string }
    | null
  if (!res.ok) {
    const d = data?.detail
    const msg =
      typeof d === "string"
        ? d
        : d && typeof d.message === "string"
          ? d.message
          : `请求失败 (${res.status})`
    throw new Error(msg)
  }
  return data as T
}

export function useBotSkills(cid: string | undefined) {
  return useQuery({
    queryKey: skKey(cid ?? ""),
    enabled: !!cid,
    queryFn: () => apiJson<SkillsList>(`/communities/${cid}/skills`),
  })
}

/** 群资料页给普通成员展示本群已启用的 @Tiro 技能口令 */
export function GroupSkillsRow({ cid }: { cid: string }) {
  const nav = useNav()
  const q = useBotSkills(cid)
  const enabled = (q.data?.items ?? []).filter((s) => s.enabled)
  if (!enabled.length && !q.data?.can_manage) return null
  return (
    <div className="glist">
      <NRow
        t="机器人技能 (Skills)"
        sub={
          enabled.length
            ? `在群里发：${enabled
                .slice(0, 3)
                .map((s) => `@Tiro ${s.trigger}`)
                .join(" · ")}`
            : "自定义 @Tiro 技能与飞书多维表格联动"
        }
        val={enabled.length ? `${enabled.length} 个` : "去配置"}
        onClick={() => void nav.push({ n: "skills", id: cid })}
      />
    </div>
  )
}

export function BotSkillsScreen({ r }: { r: Route }) {
  const cid = String(r.id ?? "")
  const qc = useQueryClient()
  const q = useBotSkills(cid)
  const [editing, setEditing] = useState<Partial<BotSkill> | null>(null)
  const [quickMode, setQuickMode] = useState<"webhook" | "bitable" | null>(null)
  const [busy, setBusy] = useState(false)

  if (q.isError)
    return (
      <>
        <NavBar t="机器人技能" />
        <ErrorBlank error={q.error} retry={() => void q.refetch()} />
      </>
    )
  if (!q.data)
    return (
      <>
        <NavBar t="机器人技能" />
        <Loading />
      </>
    )

  const { can_manage: canManage, items, presets } = q.data
  const refresh = () => qc.invalidateQueries({ queryKey: skKey(cid) })

  if (quickMode === "webhook") {
    const existingHook = items.find((s) => s.skill_type === "FEISHU_WEBHOOK")
    return (
      <FeishuWebhookQuickModal
        cid={cid}
        existing={existingHook}
        onCancel={() => setQuickMode(null)}
        onSaved={() => {
          setQuickMode(null)
          void refresh()
        }}
      />
    )
  }

  if (quickMode === "bitable") {
    const existingTable = items.find((s) => s.skill_type === "FEISHU_BITABLE")
    return (
      <FeishuBitableQuickModal
        cid={cid}
        existing={existingTable}
        onCancel={() => setQuickMode(null)}
        onSaved={() => {
          setQuickMode(null)
          void refresh()
        }}
      />
    )
  }

  if (editing) {
    return (
      <SkillEditor
        cid={cid}
        initial={editing}
        onCancel={() => setEditing(null)}
        onSaved={() => {
          setEditing(null)
          void refresh()
        }}
      />
    )
  }

  const runTest = async (s: BotSkill) => {
    const sample = await openPrompt({
      title: `试运行「${s.name}」`,
      placeholder: `模拟输入：@Tiro ${s.trigger} 后面的内容`,
      value: "我们想做一个AI社群供需对接工具，目前缺前端和财务伙伴",
      max: 300,
      ok: "立即测试",
    })
    if (sample == null) return
    setBusy(true)
    try {
      const out = await apiJson<{ reply: string }>(
        `/communities/${cid}/skills/${s.id}:test`,
        {
          method: "POST",
          body: JSON.stringify({ input_text: sample }),
        },
      )
      openAlert(`@Tiro 回复（${s.name}）`, out.reply, [{ label: "好的", style: "primary" }])
    } catch (e) {
      toast((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const toggleSkill = async (s: BotSkill, enabled: boolean) => {
    try {
      await apiJson(`/communities/${cid}/skills/${s.id}`, {
        method: "PATCH",
        body: JSON.stringify({ enabled }),
      })
      void refresh()
      toast(enabled ? "技能已启用" : "技能已停用", "check")
    } catch (e) {
      toast((e as Error).message)
    }
  }

  const removeSkill = (s: BotSkill) =>
    openAlert(`删除技能「${s.name}」？`, "删除后群成员将无法再调用该口令。", [
      { label: "取消" },
      {
        label: "删除",
        style: "danger",
        onClick: async () => {
          try {
            await apiJson(`/communities/${cid}/skills/${s.id}`, {
              method: "DELETE",
            })
            void refresh()
            toast("已删除")
          } catch (e) {
            toast((e as Error).message)
          }
        },
      },
    ])

  return (
    <>
      <NavBar
        t="机器人技能与飞书"
        right={
          canManage ? (
            <button
              type="button"
              className="link"
              onClick={() =>
                setEditing({
                  name: "",
                  trigger: "",
                  description: "",
                  skill_type: "PROMPT",
                  config_json: { prompt: "" },
                  enabled: true,
                })
              }
            >
              新建
            </button>
          ) : undefined
        }
      />
      <div className="scroll set-scroll">
        <p className="foot" style={{ marginTop: 8 }}>
          <b>零门槛飞书联动（由 Tiros 主动调用飞书）：</b>免费群即可使用全部技能，无需建飞书企业应用、无需配回调。在群里发{" "}
          <b>@Tiro 触发词 内容</b> 即可调用，也可开启新成员与供需名片自动同步到飞书。
        </p>

        {canManage ? (
          <>
            <div className="cap">飞书 30 秒极速直连（本群核心推荐）</div>
            <div className="glist">
              <NRow
                t="① 连接飞书群机器人（只需 1 个 Webhook）"
                sub="在飞书群添加自定义机器人复制链接即可，支持自动推送新成员与供需名片"
                val={
                  items.some((s) => s.skill_type === "FEISHU_WEBHOOK" && s.enabled)
                    ? "已连接 · 修改"
                    : "一键连接"
                }
                onClick={() => setQuickMode("webhook")}
              />
              <NRow
                t="② 连接飞书多维表格（粘贴表格网址 + 授权码）"
                sub="自动解析网址与第一列文本列，同时开通「@Tiro 登记」和「@Tiro 查库」"
                val={
                  items.some((s) => s.skill_type === "FEISHU_BITABLE" && s.enabled)
                    ? "已连接 · 修改"
                    : "一键连接"
                }
                onClick={() => setQuickMode("bitable")}
              />
            </div>
          </>
        ) : null}

        <div className="cap">本群已安装的技能（{items.length}）</div>
        {items.length ? (
          items.map((s) => (
            <div className="glist" key={s.id}>
              <NRow
                t={`${s.name}  ·  @Tiro ${s.trigger}`}
                sub={`${TYPE_LABEL[s.skill_type] ?? s.skill_type}${s.description ? ` · ${s.description}` : ""}`}
                val={canManage ? "编辑" : s.enabled ? "可用" : "停用"}
                onClick={canManage ? () => setEditing(s) : undefined}
              />
              {canManage ? (
                <>
                  <TRow
                    t="启用该技能"
                    on={s.enabled}
                    onChange={(v) => void toggleSkill(s, v)}
                  />
                  <div className="row" style={{ gap: 12 }}>
                    <button
                      type="button"
                      className="btn tinted sm press"
                      disabled={busy}
                      onClick={() => void runTest(s)}
                    >
                      试运行
                    </button>
                    <button
                      type="button"
                      className="btn gray sm press"
                      onClick={() => removeSkill(s)}
                    >
                      删除
                    </button>
                  </div>
                </>
              ) : null}
            </div>
          ))
        ) : (
          <Blank title="还没有安装自定义技能">
            {canManage
              ? "从下方一键选用模板，或点右上角「新建」配置专属群技能。"
              : "群主或管理员暂未给本群添加额外技能。"}
          </Blank>
        )}

        {canManage && presets.length ? (
          <>
            <div className="cap">一键安装技能模板（含飞书 / API 联动）</div>
            <div className="glist">
              {presets.map((p) => (
                <NRow
                  key={p.key}
                  t={p.name}
                  sub={`触发口令：@Tiro ${p.trigger} · ${p.description}`}
                  val="选用"
                  onClick={() =>
                    setEditing({
                      name: p.name,
                      trigger: p.trigger,
                      description: p.description,
                      skill_type: p.skill_type,
                      config_json: { ...p.config_json },
                      enabled: true,
                    })
                  }
                />
              ))}
            </div>
          </>
        ) : null}
      </div>
    </>
  )
}

function FeishuWebhookQuickModal({
  cid,
  existing,
  onCancel,
  onSaved,
}: {
  cid: string
  existing?: BotSkill
  onCancel: () => void
  onSaved: () => void
}) {
  const prev = existing?.config_json ?? {}
  const [url, setUrl] = useState(
    typeof prev.webhook_url === "string" ? prev.webhook_url : "",
  )
  const [secret, setSecret] = useState(
    typeof prev.secret === "string" ? prev.secret : "",
  )
  const [autoSync, setAutoSync] = useState(
    typeof prev.auto_sync_events === "boolean" ? prev.auto_sync_events : true,
  )
  const [sendTest, setSendTest] = useState(true)
  const [busy, setBusy] = useState(false)

  const submit = async () => {
    if (busy || !url.trim()) return
    setBusy(true)
    try {
      const res = await apiJson<{
        ok: boolean
        tested: boolean
        test_message: string
      }>(`/communities/${cid}/feishu/webhook`, {
        method: "POST",
        body: JSON.stringify({
          webhook_url: url.trim(),
          secret: secret.trim(),
          auto_sync_events: autoSync,
          send_test: sendTest,
        }),
      })
      if (sendTest && !res.tested) {
        openAlert("测试推送未通过", res.test_message, [
          { label: "我知道了", style: "primary" },
        ])
        return
      }
      toast(res.test_message, "check")
      onSaved()
    } catch (e) {
      openAlert("连接失败", (e as Error).message, [
        { label: "知道了", style: "primary" },
      ])
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <NavBar
        t="连接飞书群机器人"
        right={
          <button
            type="button"
            className="link"
            disabled={busy || !url.trim()}
            onClick={() => void submit()}
          >
            {busy ? "连接中…" : "连接"}
          </button>
        }
      />
      <div className="scroll set-scroll">
        <p className="foot" style={{ marginTop: 8 }}>
          操作步骤：打开你们的飞书群 → 右上角 <b>设置 ···</b> → <b>群机器人</b> →{" "}
          <b>添加机器人 → 自定义机器人</b> → 复制 Webhook 地址粘贴到下方即可（由
          Tiros 主动推送，零回调配置）。
        </p>
        <div className="glist">
          <Field
            label="飞书群自定义机器人 Webhook 地址"
            value={url}
            onChange={setUrl}
            max={500}
            placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/..."
          />
          <Field
            label="签名校验密钥 Secret（没勾签名校验可留空）"
            value={secret}
            onChange={setSecret}
            max={256}
            placeholder="选填"
          />
          <TRow
            t="自动同步新成员与供需名片到飞书群"
            sub="有人扫码进群或用 AI 生成供需名片时，自动发一条消息到飞书群"
            on={autoSync}
            onChange={setAutoSync}
          />
          <TRow
            t="保存后立即向飞书群发一条测试打招呼"
            on={sendTest}
            onChange={setSendTest}
          />
        </div>
        <div className="row2" style={{ padding: "12px 16px 24px" }}>
          <button type="button" className="btn gray block" onClick={onCancel}>
            返回
          </button>
          <button
            type="button"
            className="btn primary block"
            disabled={busy || !url.trim()}
            onClick={() => void submit()}
          >
            {busy ? "正在连接…" : "一键连接飞书群"}
          </button>
        </div>
      </div>
    </>
  )
}

function FeishuBitableQuickModal({
  cid,
  existing,
  onCancel,
  onSaved,
}: {
  cid: string
  existing?: BotSkill
  onCancel: () => void
  onSaved: () => void
}) {
  const prev = existing?.config_json ?? {}
  const [bitableUrl, setBitableUrl] = useState(
    typeof prev.bitable_url === "string" && prev.bitable_url
      ? prev.bitable_url
      : typeof prev.app_token === "string"
        ? prev.app_token
        : "",
  )
  const [pbt, setPbt] = useState(
    typeof prev.personal_base_token === "string" ? prev.personal_base_token : "",
  )
  const [textField, setTextField] = useState(
    typeof prev.text_field === "string" ? prev.text_field : "",
  )
  const [autoSync, setAutoSync] = useState(
    typeof prev.auto_sync_events === "boolean" ? prev.auto_sync_events : true,
  )
  const [busy, setBusy] = useState(false)

  const submit = async () => {
    if (busy || !bitableUrl.trim() || !pbt.trim()) return
    setBusy(true)
    try {
      const res = await apiJson<{
        ok: boolean
        app_token: string
        table_id: string
        text_field: string
      }>(`/communities/${cid}/feishu/bitable`, {
        method: "POST",
        body: JSON.stringify({
          bitable_url: bitableUrl.trim(),
          personal_base_token: pbt.trim(),
          text_field: textField.trim(),
          auto_sync_events: autoSync,
        }),
      })
      toast(
        `已连接多维表格（写入列：${res.text_field}），@Tiro 登记 与 @Tiro 查库 已就绪`,
        "check",
      )
      onSaved()
    } catch (e) {
      openAlert("连接多维表格失败", (e as Error).message, [
        { label: "知道了", style: "primary" },
      ])
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <NavBar
        t="连接飞书多维表格"
        right={
          <button
            type="button"
            className="link"
            disabled={busy || !bitableUrl.trim() || !pbt.trim()}
            onClick={() => void submit()}
          >
            {busy ? "连接中…" : "连接"}
          </button>
        }
      />
      <div className="scroll set-scroll">
        <p className="foot" style={{ marginTop: 8 }}>
          操作步骤：打开你的飞书多维表格 → ① 直接复制浏览器地址栏网址（含{" "}
          <b>/base/...</b>）；② 点多维表格右上角 <b>··· → 更多 → 授权码</b>{" "}
          生成一条授权码（Personal Base Token）粘贴到下方。系统会自动识别表 ID
          与第一列文本列，并同时开通 <b>@Tiro 登记</b> 和 <b>@Tiro 查库</b>！
        </p>
        <div className="glist">
          <Field
            label="① 飞书多维表格网址（直接粘贴浏览器链接）"
            value={bitableUrl}
            onChange={setBitableUrl}
            max={500}
            placeholder="https://xxx.feishu.cn/base/Bascn...?table=tbl..."
          />
          <Field
            label="② 多维表格授权码（Personal Base Token）"
            value={pbt}
            onChange={setPbt}
            max={256}
            placeholder="pt-...（多维表格右上角 ··· → 更多 → 授权码）"
          />
          <Field
            label="指定写入列名（选填，留空自动识别表格第一列文本列）"
            value={textField}
            onChange={setTextField}
            max={80}
            placeholder="留空即可自动匹配，如：文本 / 内容"
          />
          <TRow
            t="成员生成供需名片时自动写入多维表格"
            sub="开启后，群成员用 AI 生成/更新名片会自动往表格记一行"
            on={autoSync}
            onChange={setAutoSync}
          />
        </div>
        <div className="row2" style={{ padding: "12px 16px 24px" }}>
          <button type="button" className="btn gray block" onClick={onCancel}>
            返回
          </button>
          <button
            type="button"
            className="btn primary block"
            disabled={busy || !bitableUrl.trim() || !pbt.trim()}
            onClick={() => void submit()}
          >
            {busy ? "正在开通…" : "一键开通登记与查库"}
          </button>
        </div>
      </div>
    </>
  )
}

function SkillEditor({
  cid,
  initial,
  onCancel,
  onSaved,
}: {
  cid: string
  initial: Partial<BotSkill>
  onCancel: () => void
  onSaved: () => void
}) {
  const [name, setName] = useState(initial.name ?? "")
  const [trigger, setTrigger] = useState(initial.trigger ?? "")
  const [desc, setDesc] = useState(initial.description ?? "")
  const [kind, setKind] = useState<BotSkill["skill_type"]>(
    initial.skill_type ?? "PROMPT",
  )
  const [cfg, setCfg] = useState<Record<string, string>>(() => {
    const out: Record<string, string> = {}
    for (const [k, v] of Object.entries(initial.config_json ?? {})) {
      if (typeof v === "string") out[k] = v
    }
    return out
  })
  const [autoSync, setAutoSync] = useState<boolean>(() =>
    Boolean((initial.config_json ?? {}).auto_sync_events),
  )
  const [busy, setBusy] = useState(false)
  const setC = (k: string) => (v: string) => setCfg((prev) => ({ ...prev, [k]: v }))

  const save = async () => {
    if (busy || !name.trim() || !trigger.trim()) return
    setBusy(true)
    try {
      const payloadCfg: Record<string, unknown> = { ...cfg }
      if (kind === "FEISHU_WEBHOOK" || kind === "FEISHU_BITABLE") {
        payloadCfg.auto_sync_events = autoSync
      }
      const body = {
        name: name.trim(),
        trigger: trigger.trim(),
        description: desc.trim(),
        skill_type: kind,
        config_json: payloadCfg,
        enabled: initial.enabled ?? true,
      }
      if (initial.id) {
        await apiJson(`/communities/${cid}/skills/${initial.id}`, {
          method: "PATCH",
          body: JSON.stringify(body),
        })
      } else {
        await apiJson(`/communities/${cid}/skills`, {
          method: "POST",
          body: JSON.stringify(body),
        })
      }
      toast("技能已保存", "check")
      onSaved()
    } catch (e) {
      toast((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <NavBar
        t={initial.id ? "编辑技能" : "新建技能"}
        right={
          <button
            type="button"
            className="link"
            disabled={busy || !name.trim() || !trigger.trim()}
            onClick={() => void save()}
          >
            {busy ? "保存中…" : "保存"}
          </button>
        }
      />
      <div className="scroll set-scroll">
        <div className="cap">技能类型</div>
        <div className="glist">
          {(Object.keys(TYPE_LABEL) as BotSkill["skill_type"][]).map((k) => (
            <NRow
              key={k}
              t={TYPE_LABEL[k]}
              val={kind === k ? "已选 ✓" : ""}
              onClick={() => setKind(k)}
            />
          ))}
        </div>

        <div className="cap">基本信息</div>
        <div className="glist">
          <Field
            label="技能名称"
            value={name}
            onChange={setName}
            max={40}
            placeholder="例如：登记到飞书供需表"
          />
          <Field
            label="群聊触发词"
            value={trigger}
            onChange={setTrigger}
            max={32}
            placeholder="例如：登记（群里发 @Tiro 登记 内容）"
          />
          <Field
            label="用途说明"
            value={desc}
            onChange={setDesc}
            max={200}
            placeholder="告诉群成员这个技能是做什么的"
          />
        </div>

        <div className="cap">执行参数（{TYPE_LABEL[kind]}）</div>
        <div className="glist">
          {kind === "PROMPT" ? (
            <Field
              label="AI 技能提示词"
              area
              max={2000}
              value={cfg.prompt ?? ""}
              onChange={setC("prompt")}
              placeholder="写明希望 Tiro 如何处理群成员发来的内容、输出什么格式…"
            />
          ) : null}

          {kind === "FEISHU_WEBHOOK" ? (
            <>
              <Field
                label="飞书机器人 Webhook URL"
                value={cfg.webhook_url ?? ""}
                onChange={setC("webhook_url")}
                max={500}
                placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/..."
              />
              <Field
                label="签名校验密钥 Secret（选填）"
                value={cfg.secret ?? ""}
                onChange={setC("secret")}
                max={256}
                placeholder="飞书机器人开启签名校验时填写"
              />
              <Field
                label="消息标题前缀"
                value={cfg.title_prefix ?? "Tiros 社群同步"}
                onChange={setC("title_prefix")}
                max={30}
              />
              <TRow
                t="自动同步新成员与供需名片到飞书群"
                on={autoSync}
                onChange={setAutoSync}
              />
            </>
          ) : null}

          {kind === "FEISHU_BITABLE" ? (
            <>
              <Field
                label="操作模式（WRITE 写入 / READ 查询）"
                value={cfg.mode ?? "WRITE"}
                onChange={setC("mode")}
                max={16}
                placeholder="WRITE 或 READ"
              />
              <Field
                label="飞书多维表格网址（粘贴含 /base/ 的链接可免填下方两个 ID）"
                value={cfg.bitable_url ?? ""}
                onChange={setC("bitable_url")}
                max={500}
                placeholder="https://xxx.feishu.cn/base/Bascn...?table=tbl..."
              />
              <Field
                label="多维表格 App Token（粘贴上方网址可留空）"
                value={cfg.app_token ?? ""}
                onChange={setC("app_token")}
                max={120}
                placeholder="多维表格链接 /base/ 后面的那串字符"
              />
              <Field
                label="数据表 Table ID（网址含 ?table=tbl... 可留空）"
                value={cfg.table_id ?? ""}
                onChange={setC("table_id")}
                max={80}
                placeholder="tbl 开头的表 ID"
              />
              <Field
                label="写入的目标文本列名"
                value={cfg.text_field ?? "内容"}
                onChange={setC("text_field")}
                max={80}
                placeholder="默认自动匹配第一列文本列"
              />
              <Field
                label="多维表格授权码 Personal Base Token（或填下方飞书自建应用）"
                value={cfg.personal_base_token ?? ""}
                onChange={setC("personal_base_token")}
                max={256}
                placeholder="在多维表格右上角 ··· → 更多 → 授权码获取"
              />
              <Field
                label="飞书应用 App ID（选填）"
                value={cfg.app_id ?? ""}
                onChange={setC("app_id")}
                max={120}
                placeholder="cli_..."
              />
              <Field
                label="飞书应用 App Secret（选填）"
                value={cfg.app_secret ?? ""}
                onChange={setC("app_secret")}
                max={256}
                placeholder="自建应用密钥"
              />
              {(cfg.mode ?? "WRITE").toUpperCase() === "WRITE" ? (
                <TRow
                  t="成员生成供需名片时自动写入多维表格"
                  on={autoSync}
                  onChange={setAutoSync}
                />
              ) : null}
            </>
          ) : null}

          {kind === "HTTP_API" ? (
            <>
              <Field
                label="请求方法（POST 或 GET）"
                value={cfg.method ?? "POST"}
                onChange={setC("method")}
                max={10}
                placeholder="POST"
              />
              <Field
                label="接口地址 URL"
                value={cfg.url ?? ""}
                onChange={setC("url")}
                max={500}
                placeholder="https://api.example.com/query"
              />
              <Field
                label="鉴权 Header 名（默认 Authorization）"
                value={cfg.header_name ?? "Authorization"}
                onChange={setC("header_name")}
                max={64}
              />
              <Field
                label="API Key / Bearer Token（选填）"
                value={cfg.api_key ?? ""}
                onChange={setC("api_key")}
                max={256}
                placeholder="服务端加密保存，前端自动脱敏"
              />
            </>
          ) : null}
        </div>

        <div className="row2" style={{ padding: "8px 16px 24px" }}>
          <button type="button" className="btn gray block" onClick={onCancel}>
            取消返回
          </button>
          <button
            type="button"
            className="btn primary block"
            disabled={busy || !name.trim() || !trigger.trim()}
            onClick={() => void save()}
          >
            {busy ? "正在保存…" : "保存技能"}
          </button>
        </div>
      </div>
    </>
  )
}
