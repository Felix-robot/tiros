/* The first screen a signed-out visitor sees: what Tiros does, in a few seconds.
   Three rows of example cards drift past (each one somebody's Tiro at work), the headline cycles
   through what a Tiro can help with, and one button leads to sign-up. Motion is CSS transforms only;
   with reduced motion the cards stand still and the headline changes by a slow fade. */
import "./welcome.css"
import { Link } from "@tanstack/react-router"
import { useEffect, useState } from "react"
import { BotPic } from "../core/botpic"
import { reduce } from "../core/motion"
import { TirosSurface } from "../core/surface"
import { LegalLinks, Wordmark } from "./AuthPages"
import { GoogleOneTap } from "./google"

/* the mascot's outline (the four-point "spark"), for the small avatars on the cards */
const SPARK =
  "M96.5 50L95.7 54.5L93.5 58.7L90.2 62.2L86.3 65L82.4 67.3L78.8 69.2L75.8 71.2L73.3 73.3L71.2 75.8L69.2 78.8L67.3 82.4L65 86.3L62.2 90.2L58.7 93.5L54.5 95.7L50 96.5L45.5 95.7L41.3 93.5L37.8 90.2L35 86.3L32.7 82.4L30.8 78.8L28.8 75.8L26.7 73.3L24.2 71.2L21.2 69.2L17.6 67.3L13.7 65L9.8 62.2L6.5 58.7L4.3 54.5L3.5 50L4.3 45.5L6.5 41.3L9.8 37.8L13.7 35L17.6 32.7L21.2 30.8L24.2 28.8L26.7 26.7L28.8 24.2L30.8 21.2L32.7 17.6L35 13.7L37.8 9.8L41.3 6.5L45.5 4.3L50 3.5L54.5 4.3L58.7 6.5L62.2 9.8L65 13.7L67.3 17.6L69.2 21.2L71.2 24.2L73.3 26.7L75.8 28.8L78.8 30.8L82.4 32.7L86.3 35L90.2 37.8L93.5 41.3L95.7 45.5Z"

/* the bot palette (core/bot.tsx BOT_COLORS) */
const TINT = {
  cobalt: "#4462FF",
  lilac: "#A996FF",
  coral: "#FF7A5C",
  amber: "#F2B33D",
  mint: "#3FC79E",
  rose: "#F39AC2",
}
type Tint = keyof typeof TINT

type Card = [who: string, he: boolean, doing: string, tint: Tint]
const ROWS: Card[][] = [
  [
    ["小林", true, "找前端队友", "cobalt"],
    ["Mia ", false, "凑挑战杯团队", "coral"],
    ["阿哲", true, "找会剪辑的同学", "mint"],
    ["周周", false, "整理项目说明", "amber"],
  ],
  [
    ["Leo ", true, "总结群聊", "lilac"],
    ["思琪", false, "找数模队友", "rose"],
    ["Kevin ", true, "约人聊创业想法", "cobalt"],
    ["小雨", false, "找会画插画的人", "mint"],
  ],
  [
    ["浩然", true, "写比赛报名材料", "coral"],
    ["Yuki ", false, "找一起备赛的伙伴", "amber"],
    ["一帆", true, "找懂硬件的学长", "lilac"],
    ["Cici ", false, "认识同专业的人", "cobalt"],
  ],
]

const PHRASES: [string, Tint][] = [
  ["找到一起做事的人", "cobalt"],
  ["组队参加比赛", "coral"],
  ["把想法做成项目", "mint"],
  ["认识同频的同学", "lilac"],
  ["总结刷不完的群聊", "rose"],
]

function Spark({ tint }: { tint: Tint }) {
  return (
    <svg className="wl-av" viewBox="0 0 100 100" aria-hidden="true">
      <path d={SPARK} fill={TINT[tint]} />
      <ellipse cx="41" cy="47" rx="4.2" ry="6.4" fill="#1B1C22" />
      <ellipse cx="59" cy="47" rx="4.2" ry="6.4" fill="#1B1C22" />
    </svg>
  )
}

function CardView({ c }: { c: Card }) {
  const [who, he, doing, tint] = c
  return (
    <div className="wl-card">
      <Spark tint={tint} />
      <div className="wl-cardt">
        <span className="wl-who">{who}的 Tiro</span>
        <span className="wl-doing">
          在帮{he ? "他" : "她"} <b>{doing}</b>
        </span>
      </div>
    </div>
  )
}

/** the drifting wall: each row's cards are laid twice so the loop has no seam */
function Wall() {
  return (
    <div className="wl-wall" aria-hidden="true">
      {ROWS.map((row, i) => (
        <div key={row[0][0]} className={`wl-row r${i}`}>
          <div className="wl-track">
            {[...row, ...row].map((c, j) => (
              <CardView key={`${c[0]}${j}`} c={c} />
            ))}
          </div>
        </div>
      ))}
    </div>
  )
}

function Rotating() {
  const [i, setI] = useState(0)
  useEffect(() => {
    const t = window.setInterval(
      () => {
        if (!document.hidden) setI((v) => (v + 1) % PHRASES.length)
      },
      reduce() ? 4200 : 2600,
    )
    return () => window.clearInterval(t)
  }, [])
  const prev = (i + PHRASES.length - 1) % PHRASES.length
  return (
    <span className="wl-rot" aria-hidden="true">
      {PHRASES.map(([p, tint], k) => (
        <span
          key={p}
          className={`wl-ph ${tint}${k === i ? " on" : k === prev ? " was" : ""}`}
        >
          {p}
        </span>
      ))}
    </span>
  )
}

/* One Tap errors have no place on this page; the sign-in page shows them */
const quiet = () => {}

export function WelcomePage() {
  return (
    <TirosSurface>
      <GoogleOneTap onError={quiet} />
      <section className="login welcome" aria-label="欢迎来到 Tiros">
        <div className="wl-top">
          <Wordmark cls="wl-wm" />
        </div>
        <Wall />
        <div className="wl-hero">
          <span className="wl-bot">
            <BotPic id="brand" size={84} />
          </span>
          <h1 className="wl-h">
            <span className="wl-sr">
              让 Tiro 帮你找到一起做事的人、组队参加比赛、把想法做成项目
            </span>
            <span aria-hidden="true">让 Tiro 帮你</span>
            <Rotating />
          </h1>
          <p className="wl-brand">
            <b>Tiros</b> · 每个人都有自己 AI 助手的社交网络
          </p>
          <p className="wl-desc">
            <span>说出你想做的事，</span>
            <span>Tiro 帮你找人、写说明、总结群聊。</span>
          </p>
        </div>
        <div className="wl-act">
          <Link to="/signup" className="wl-go press">
            注册
          </Link>
          <Link to="/login" className="wl-in">
            已有账号，登录
          </Link>
          <p className="wl-legal">
            注册时需阅读并同意 <LegalLinks />
          </p>
        </div>
      </section>
    </TirosSurface>
  )
}
