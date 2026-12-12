/**
 * Tiros App 外壳（app-shell/，Capacitor）的网页端小钩子。普通浏览器里什么都不做。
 *
 * 接入：在 frontend/src/main.tsx 顶部加一行 `import "./platform/appShell"`（由负责前端的人加）。
 * 不 import 也能用：返回键、外链、深度链接、离线页都在原生侧做好了；这里只补两件事：
 *   1. 跟随 Tiros 的亮/暗主题切换状态栏颜色（原生默认是亮色 #F7F7F5 + 深色字）；
 *   2. 给 <html> 加 data-shell="app"，CSS 想区分 App 和网页时可用（例如隐藏「添加到主屏幕」提示）。
 * 不引入 @capacitor/* 包：远程 URL 模式下原生会注入 window.Capacitor。
 */

type StatusBarPlugin = {
  setStyle(o: { style: "LIGHT" | "DARK" }): Promise<void>
  setBackgroundColor(o: { color: string }): Promise<void>
}
type CapacitorGlobal = {
  isNativePlatform?: () => boolean
  getPlatform?: () => string
  Plugins?: { StatusBar?: StatusBarPlugin }
}

const cap = (window as unknown as { Capacitor?: CapacitorGlobal }).Capacitor

export const isAppShell = !!cap?.isNativePlatform?.()

if (isAppShell) {
  document.documentElement.dataset.shell = "app"
  document.documentElement.dataset.shellPlatform = cap?.getPlatform?.() ?? ""

  const bar = cap?.Plugins?.StatusBar
  let last = ""
  // core/theme.ts 的 applyTheme 会写 data-theme 和 meta[name=theme-color]，这里只读不改
  const apply = () => {
    const dark = document.querySelector('[data-theme="dark"]') !== null
    const meta = document.querySelector<HTMLMetaElement>(
      "meta[name=theme-color]",
    )
    const color = meta?.content || (dark ? "#0E0E10" : "#F7F7F5")
    const key = `${dark}${color}`
    if (!bar || key === last) return
    last = key
    // 插件里 style "DARK" = 浅色字（给深色背景），"LIGHT" = 深色字
    void bar.setStyle({ style: dark ? "DARK" : "LIGHT" }).catch(() => {})
    void bar.setBackgroundColor({ color }).catch(() => {})
  }
  apply()
  new MutationObserver(apply).observe(document.documentElement, {
    subtree: true,
    attributes: true,
    attributeFilter: ["data-theme", "content"],
  })
}
