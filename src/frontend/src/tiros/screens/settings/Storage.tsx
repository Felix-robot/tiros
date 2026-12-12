/* 存储与数据 (V9 storage) and 关于 Tiros (V9 about).
   storage shows what this browser keeps for Tiros (localStorage, sessionStorage, the in-memory cache of this visit)
   and clears it: 清除本机缓存 removes this device's copy and signs out; nothing on the server is deleted.
   about: version (package version + build hash), legal texts, open-source licences. There is no update service:
   a web app is always the latest build, so V9's 检查更新 is replaced by that sentence. */
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useNavigate } from "@tanstack/react-router"
import { useState } from "react"
import { LegalSheet } from "../../auth/legal"
import { BotPic } from "../../core/botpic"
import { Loading, NavBar, NRow } from "../../core/kit"
import { confirmDialog, openLayer, Sheet, toast } from "../../core/layers"
import { useNav } from "../../core/nav"
import { fmtSize } from "../../core/util"
import { signOutHere } from "./accountApi"
import { appVersion } from "./Settings"
import "./settings.css"

/* ---------------- 存储与数据 ---------------- */
const GROUPS: [label: string, test: (k: string) => boolean][] = [
  ["登录状态", (k) => k === "access_token"],
  [
    "外观设置",
    (k) =>
      k === "tiros-ui" ||
      k === "tiros-fx" ||
      k === "vite-ui-theme" ||
      /accent/i.test(k),
  ],
  ["同意记录和隐私设置", (k) => /consent|privacy/i.test(k)],
  ["草稿和浏览记录", (k) => /draft|feed|seen|recent|hidden|unread/i.test(k)],
  ["旧版本留下的数据", (k) => k.startsWith("tiro.") || k.startsWith("tiro-")],
]
const bytes = (s: string) => new Blob([s]).size

function scan() {
  const parts = new Map<string, { n: number; keys: number }>()
  const add = (label: string, n: number) => {
    const p = parts.get(label) ?? { n: 0, keys: 0 }
    parts.set(label, { n: p.n + n, keys: p.keys + 1 })
  }
  let total = 0
  const each = (st: Storage, session: boolean) => {
    for (let i = 0; i < st.length; i++) {
      const k = st.key(i)
      if (k == null) continue
      const n = bytes(k) + bytes(st.getItem(k) ?? "")
      total += n
      add(
        session
          ? "本次打开的临时记录"
          : (GROUPS.find(([, t]) => t(k))?.[0] ?? "其他"),
        n,
      )
    }
  }
  try {
    each(localStorage, false)
    each(sessionStorage, true)
  } catch {
    /* storage blocked: nothing to show */
  }
  return { total, parts: [...parts.entries()].sort((a, b) => b[1].n - a[1].n) }
}

/** the in-memory answers of this visit (React Query), as JSON */
function cacheSize(qc: ReturnType<typeof useQueryClient>) {
  let n = 0
  for (const q of qc.getQueryCache().getAll()) {
    try {
      n += bytes(JSON.stringify(q.state.data ?? null))
    } catch {
      /* not serialisable: skip */
    }
  }
  return { n }
}

export function StorageScreen() {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [, setTick] = useState(0)
  /* read on every render: the page renders rarely, and after clearing it must show the new state */
  const st = scan()
  const cache = cacheSize(qc)
  const max = Math.max(cache.n, ...st.parts.map(([, p]) => p.n), 1)
  const rows: [string, number][] = [
    ...st.parts.map(([l, p]) => [l, p.n] as [string, number]),
    ["本次打开时缓存的内容", cache.n],
  ]

  const wipe = async () => {
    if (
      !(await confirmDialog({
        title: "清除本机缓存？",
        msg: "会清除这台设备上保存的 Tiros 数据（登录状态、外观设置、草稿等），并退出登录。你的账号、聊天记录、主页和帖子都在服务器上，不会被删除。",
        ok: "清除并退出",
        danger: true,
      }))
    )
      return
    try {
      localStorage.clear()
      sessionStorage.clear()
      indexedDB?.deleteDatabase("tiro-local-media")
      if ("caches" in window)
        for (const k of await caches.keys()) await caches.delete(k)
    } catch {
      /* partly blocked: what could be cleared is gone */
    }
    setTick((t) => t + 1)
    signOutHere(qc)
    void navigate({ to: "/login" }).then(() => toast("本机缓存已清除"))
  }

  return (
    <>
      <NavBar t="存储与数据" />
      <div className="scroll set-scroll">
        <div className="st-total">
          <b>{fmtSize(st.total + cache.n)}</b>
          <small>这台设备上的 Tiros 数据</small>
        </div>
        <div className="glist set">
          {rows.map(([label, n]) => (
            <div className="row" key={label}>
              <span className="tx">
                <b>{label}</b>
                <span className="st-bar">
                  <i
                    style={{
                      width: `${Math.max(2, (n / max) * 100).toFixed(1)}%`,
                    }}
                  />
                </span>
              </span>
              <span className="val">{fmtSize(n)}</span>
            </div>
          ))}
        </div>
        <p className="foot">
          这些内容只保存在这台设备的浏览器里，用来记住登录和你的设置、加快打开速度。你的账号、聊天记录、主页和帖子保存在服务器上。
        </p>
        <div className="glist set">
          <button
            type="button"
            className="row center press danger"
            onClick={() => void wipe()}
          >
            <span className="tx" style={{ flex: "none" }}>
              <b>清除本机缓存</b>
            </span>
          </button>
        </div>
      </div>
    </>
  )
}

/* ---------------- 关于 Tiros ---------------- */
const LIBS =
  "Tiros 网页版使用了以下开源软件：React、React DOM、TanStack Query、TanStack Router、axios、qrcode-generator（以上为 MIT 许可），jsQR（Apache-2.0 许可）。Tiros 形象使用的组件及其许可如下。"

function Licences() {
  const txt = useQuery({
    queryKey: ["tiros", "people", "licences"],
    queryFn: async () => {
      const r = await fetch("/vendor/LICENSES.txt")
      if (!r.ok) throw new Error(String(r.status))
      return r.text()
    },
    staleTime: Number.POSITIVE_INFINITY,
  })
  return (
    <Sheet
      title="开源许可"
      left={null}
      right={{ label: "完成" }}
      snaps={[0.94]}
    >
      <p className="foot">{LIBS}</p>
      {txt.isPending ? (
        <Loading />
      ) : (
        <pre className="st-lic">
          {txt.data ?? "许可文本没有加载出来，请稍后再试。"}
        </pre>
      )}
    </Sheet>
  )
}

export function AboutScreen() {
  const nav = useNav()
  const v = appVersion()
  return (
    <>
      <NavBar t="关于 Tiros" />
      <div className="scroll set-scroll">
        <div className="about-hero">
          <span className="about-mark st-brand">
            <BotPic id="brand" size={58} cls="calm" />
          </span>
          <b>Tiros</b>
          <small>
            版本 {v.version}
            {v.build ? ` · 构建 ${v.build}` : " · 开发版"}
          </small>
        </div>
        <div className="glist set">
          <NRow
            icon="help"
            t="帮助中心"
            onClick={() => void nav.push({ n: "help" })}
          />
          <NRow
            icon="file"
            t="用户协议"
            onClick={() => openLayer(<LegalSheet kind="terms" />, "sheet")}
          />
          <NRow
            icon="shield"
            t="隐私政策"
            onClick={() => openLayer(<LegalSheet kind="privacy" />, "sheet")}
          />
          <NRow
            icon="folder"
            t="开源许可"
            onClick={() => openLayer(<Licences />, "sheet")}
          />
        </div>
        <p className="foot">网页版每次打开都会使用最新版本，不需要手动更新。</p>
      </div>
    </>
  )
}
