/* 设置 (V9 settings): a search that reaches every setting, then the groups of pages; 管理后台 for superusers. */
import { useState } from "react"
import { isIOSWeChat } from "@/lib/platform"
import { version } from "../../../../package.json"
import { useMe } from "../../api/me"
import { Blank, NavBar, NRow, SearchField } from "../../core/kit"
import { useNav } from "../../core/nav"
import { usePrefs } from "../../core/prefs"
import { norm } from "../../core/util"
import { hlt } from "../contacts/Contacts"
import { useReplayGuide } from "../tiros/guide"
import "./settings.css"

/** the version shown in settings and 关于: package version plus the build's file hash (`开发版` when served by vite) */
export function appVersion() {
  const s = document.querySelector<HTMLScriptElement>(
    'script[type="module"][src*="/assets/"]',
  )
  const m = s?.src.match(/-([A-Za-z0-9_-]{6,})\.js$/)
  return { version, build: m ? m[1].slice(0, 8) : null }
}

const INDEX: [to: string, label: string, sub: string][] = [
  ["account", "账号与安全", "Tiros 号、主页链接、我的二维码"],
  ["account", "邮箱", "账号与安全"],
  ["account", "修改密码", "账号与安全"],
  ["account", "退出所有设备", "账号与安全"],
  ["account", "退出登录", "账号与安全"],
  ["account", "注销账号", "账号与安全"],
  ["privacy", "谁可以查看我的主页", "隐私"],
  ["privacy", "谁可以通过搜索找到我", "隐私"],
  ["privacy", "谁可以查看我的关注和关注者", "隐私"],
  ["privacy", "公开主页回复记录", "隐私"],
  ["privacy", "接受陌生人的协作邀请", "隐私"],
  ["privacy", "出现在 Tiro 推荐中", "隐私 · 不被推荐给别人"],
  ["blocked", "屏蔽名单", "隐私"],
  ["notif", "群消息", "通知"],
  ["notif", "私聊消息", "通知"],
  ["notif", "协作邀请", "通知"],
  ["notif", "评论和回复", "通知"],
  ["notif", "新的关注者", "通知"],
  ["notif", "Tiros 提醒", "通知"],
  ["look", "深色模式", "外观"],
  ["look", "强调色", "外观"],
  ["look", "动态效果", "外观"],
  ["look", "大号聊天文字", "外观"],
  ["perms", "记忆", "权限与记忆"],
  ["perms", "个性化推荐", "权限与记忆 · Tiro 用记忆和标签帮我找人"],
  ["perms", "主页标签", "权限与记忆"],
  ["perms", "相机", "权限与记忆"],
  ["perms", "照片和文件", "权限与记忆"],
  ["storage", "清除本机缓存", "存储与数据"],
  ["openapi", "开放 API 与飞书接入", "API Key、飞书多维表格、外部数据库联动"],
  ["help", "帮助中心", ""],
  ["guide", "重新查看新手引导", "帮助中心"],
  ["about", "版本", "关于 Tiros"],
  ["about", "用户协议", "关于 Tiros"],
  ["about", "隐私政策", "关于 Tiros"],
  ["about", "开源许可", "关于 Tiros"],
]

const THEME_LABEL = { light: "浅色", dark: "深色", system: "跟随系统" } as const

let setQ = ""

export function SettingsScreen() {
  const me = useMe()
  const nav = useNav()
  const prefs = usePrefs()
  const [q, setq] = useState(setQ)
  const change = (v: string) => {
    setQ = v
    setq(v)
  }
  const nq = norm(q)
  const hits = nq
    ? INDEX.filter(([, l, sub]) => norm(l + sub).includes(nq))
    : []
  const replay = useReplayGuide()
  const go = (n: string) => () =>
    n === "guide" ? replay() : void nav.push({ n })
  return (
    <>
      <NavBar t="设置" />
      <div className="scroll set-scroll">
        <SearchField value={q} onChange={change} placeholder="搜索设置" />
        {nq ? (
          hits.length ? (
            <div className="glist set">
              {hits.map(([to, l, sub]) => (
                <NRow
                  key={to + l}
                  t={hlt(l, q.trim())}
                  sub={sub || undefined}
                  onClick={go(to)}
                />
              ))}
            </div>
          ) : (
            <Blank>没有找到「{q.trim()}」</Blank>
          )
        ) : (
          <>
            <div className="glist set">
              <NRow
                icon="at"
                t="账号与安全"
                val={me.handle ?? ""}
                onClick={go("account")}
              />
              <NRow icon="lock" t="隐私" onClick={go("privacy")} />
              <NRow icon="bell" t="通知" onClick={go("notif")} />
              <NRow
                icon="palette"
                t="外观"
                val={THEME_LABEL[prefs.theme]}
                onClick={go("look")}
              />
              <NRow icon="key" t="权限与记忆" onClick={go("perms")} />
              <NRow icon="storage" t="存储与数据" onClick={go("storage")} />
              <NRow
                icon="spark"
                t="开放 API 与飞书接入"
                sub="API Key、飞书多维表格与外部接口"
                onClick={go("openapi")}
              />
            </div>
            <div className="glist set">
              <NRow icon="help" t="帮助中心" onClick={go("help")} />
              <NRow icon="compass" t="重新查看新手引导" onClick={replay} />
              <NRow
                icon="info"
                t="关于 Tiros"
                val={`版本 ${appVersion().version}`}
                onClick={go("about")}
              />
            </div>
            {me.isAdmin ? (
              <div className="glist set">
                <NRow icon="shield" t="管理后台" onClick={go("admin")} />
              </div>
            ) : null}
          </>
        )}
      </div>
    </>
  )
}

/** 管理后台: the admin pages are a separate site section (/admin) */
export function AdminScreen() {
  const me = useMe()
  return (
    <>
      <NavBar t="管理后台" />
      <div className="scroll set-scroll">
        {me.ready && !me.isAdmin ? (
          <Blank title="只有管理员可以使用">管理后台只对管理员账号开放。</Blank>
        ) : (
          <>
            <div className="glist set">
              <NRow
                icon="shield"
                t="打开管理后台"
                sub="用户、内容和举报的管理页面"
                onClick={() =>
                  /* iOS WeChat: no history entry (its toolbar would appear for good) */
                  isIOSWeChat
                    ? window.location.replace("/admin")
                    : window.location.assign("/admin")
                }
              />
            </div>
            <p className="foot">
              管理后台是单独的页面，用浏览器的返回键回到 Tiros。
            </p>
          </>
        )}
      </div>
    </>
  )
}
