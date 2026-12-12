/* 设置 → 开放 API 与飞书接入：创建/管理 tiros_sk_ 开放密钥，连接飞书多维表格、飞书自动化、Dify、n8n 或外部数据库。 */
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import { authFetch } from "../../api/base"
import { Blank, ErrorBlank, Loading, NavBar, NRow } from "../../core/kit"
import { openAlert, openPrompt, toast } from "../../core/layers"

interface ApiKeyItem {
  id: string
  name: string
  key_prefix: string
  scopes: string[]
  last_used_at: string | null
  created_at: string
}

interface ApiKeyCreated extends ApiKeyItem {
  api_key: string
}

const KEY_Q = ["tiros", "api-keys"] as const

async function callApi<T>(path: string, init?: RequestInit): Promise<T> {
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
    throw new Error(
      typeof d === "string"
        ? d
        : d && typeof d.message === "string"
          ? d.message
          : `请求失败 (${res.status})`,
    )
  }
  return data as T
}

export function OpenApiScreen() {
  const qc = useQueryClient()
  const [newKey, setNewKey] = useState<string | null>(null)
  const q = useQuery({
    queryKey: KEY_Q,
    queryFn: () => callApi<ApiKeyItem[]>("/integrations/api-keys"),
  })

  const copy = (text: string, msg: string) =>
    void navigator.clipboard?.writeText(text).then(
      () => toast(msg, "check"),
      () => toast("无法访问剪贴板，请手动复制"),
    )

  const createKey = async () => {
    const name = await openPrompt({
      title: "创建开放 API Key",
      placeholder: "用途备注，如：飞书多维表格供需同步",
      max: 60,
      ok: "生成密钥",
      validate: (v) => (v.trim() ? null : "请填写密钥名称"),
    })
    if (!name?.trim()) return
    try {
      const created = await callApi<ApiKeyCreated>("/integrations/api-keys", {
        method: "POST",
        body: JSON.stringify({
          name: name.trim(),
          scopes: ["read", "write", "feishu"],
        }),
      })
      setNewKey(created.api_key)
      void qc.invalidateQueries({ queryKey: KEY_Q })
      toast("API Key 已生成，请立即复制保存", "check")
    } catch (e) {
      toast((e as Error).message)
    }
  }

  const revokeKey = (k: ApiKeyItem) =>
    openAlert(`吊销密钥「${k.name}」？`, "吊销后使用该密钥的飞书或外部脚本将立即失效。", [
      { label: "取消" },
      {
        label: "吊销",
        style: "danger",
        onClick: async () => {
          try {
            await callApi(`/integrations/api-keys/${k.id}`, {
              method: "DELETE",
            })
            void qc.invalidateQueries({ queryKey: KEY_Q })
            toast("密钥已吊销")
          } catch (e) {
            toast((e as Error).message)
          }
        },
      },
    ])

  const origin = typeof location !== "undefined" ? location.origin : "https://tiro.tryalook.cn"
  const supplyEndpoint = `${origin}/api/v1/open/communities/{群ID}/supply-demand`

  return (
    <>
      <NavBar
        t="开放 API 与数据导出"
        right={
          <button
            type="button"
            className="link"
            onClick={() => void createKey()}
          >
            新建密钥
          </button>
        }
      />
      <div className="scroll set-scroll">
        <p className="foot" style={{ marginTop: 8 }}>
          <b>飞书直连推荐走零配置模式：</b>想要连接飞书群或飞书多维表格，请直接进入
          <b>「群聊 → 管理 → 机器人技能与飞书」</b>粘贴链接一键直连（由 Tiros
          主动调用飞书，无需建企业应用、无需配回调也无需本页密钥）。本页 API Key
          仅供外部脚本、Dify、n8n 或数据库主动拉取 Tiros 数据使用。
        </p>

        {newKey ? (
          <>
            <div className="cap">新生成的密钥（仅显示这一次，请立即保存）</div>
            <div className="glist">
              <NRow
                t={newKey}
                sub="放在请求头 X-API-Key 或 Authorization: Bearer 中即可调用平台数据接口"
                val="复制"
                onClick={() => copy(newKey, "API Key 已复制")}
              />
            </div>
          </>
        ) : null}

        <div className="cap">我的开放 API 密钥</div>
        {q.isLoading ? (
          <Loading />
        ) : q.isError ? (
          <ErrorBlank error={q.error} retry={() => void q.refetch()} />
        ) : q.data?.length ? (
          <div className="glist">
            {q.data.map((k) => (
              <NRow
                key={k.id}
                t={k.name}
                sub={`${k.key_prefix} · 权限：${k.scopes.join("/")}`}
                val="吊销"
                onClick={() => revokeKey(k)}
              />
            ))}
          </div>
        ) : (
          <Blank title="还没有 API Key">
            如需从外部脚本、Coze、Dify、n8n 或自建数据库拉取本平台供需数据，点右上角「新建密钥」生成 tiros_sk_ 密钥。
          </Blank>
        )}

        <div className="cap">外部数据库 / 脚本拉取接口（点击复制）</div>
        <div className="glist">
          <NRow
            t="社群成员名片与帖子供需 JSON 导出接口"
            sub={supplyEndpoint}
            val="复制"
            onClick={() => copy(supplyEndpoint, "供需数据接口模板已复制")}
          />
        </div>
      </div>
    </>
  )
}
