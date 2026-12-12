/* Where the page is running: WeChat's in-app browser, iOS or Android, installed to the home screen or not. */

const ua = typeof navigator === "undefined" ? "" : navigator.userAgent

export const isWeChat = /MicroMessenger/i.test(ua)

const isIOS =
  /iPhone|iPad|iPod/i.test(ua) ||
  /* iPadOS reports itself as a Mac */
  (/Macintosh/.test(ua) &&
    typeof navigator !== "undefined" &&
    navigator.maxTouchPoints > 1)

/** WeChat on iPhone/iPad shows a back/forward toolbar at the bottom as soon as the page has a history entry
    to go back to, and keeps it there. The app avoids making history entries there (main.tsx, App.tsx
    useBackTrap). */
export const isIOSWeChat = isWeChat && isIOS

/** opened from a home-screen icon (Android Chrome install, iOS Safari 添加到主屏幕) */
export function isStandalone(): boolean {
  if (typeof window === "undefined") return false
  return (
    window.matchMedia?.("(display-mode: standalone)").matches ||
    (navigator as { standalone?: boolean }).standalone === true
  )
}

/** which 添加到主屏幕 instructions fit this browser; null where installing makes no sense (WeChat and other
    in-app browsers, desktop, already installed) */
export function installPlatform(): "ios" | "android" | null {
  if (isWeChat || isStandalone()) return null
  /* other in-app browsers (QQ, Weibo, Alipay, Douyin, Feishu…) cannot add to the home screen either */
  if (
    /QQ\/|Weibo|AlipayClient|aweme|Lark|DingTalk|FBAN|FBAV|Instagram/i.test(ua)
  )
    return null
  if (isIOS) {
    /* only Safari can add to the home screen on older iOS; Chrome/Firefox/Edge on iOS show their own UI */
    return /CriOS|FxiOS|EdgiOS/i.test(ua) ? null : "ios"
  }
  if (/Android/i.test(ua)) return "android"
  return null
}
