/* 外观 (V9 look): light / dark / system, ten accents, a live preview, motion, and the larger chat text step.
   Everything here is stored on this device only (core/prefs.ts). */
import { Ico } from "../../core/icons"
import { NavBar, TRow } from "../../core/kit"
import { setPrefs, type ThemeMode, usePrefs } from "../../core/prefs"
import { THEMES } from "../../core/themes"
import "./settings.css"

const MODES: [ThemeMode, string, "l" | "d" | "sys"][] = [
  ["light", "浅色", "l"],
  ["dark", "深色", "d"],
  ["system", "跟随系统", "sys"],
]

/* each half of the 跟随系统 thumbnail is a whole light or dark thumbnail cut down the middle */
const Half = ({ k }: { k: "l" | "d" }) => (
  <span className={`half ${k}`}>
    <i className="a" />
    <i />
    <i />
  </span>
)

export function LookScreen() {
  const p = usePrefs()
  const sysReduce = window.matchMedia(
    "(prefers-reduced-motion: reduce)",
  ).matches
  return (
    <>
      <NavBar t="外观" />
      <div className="scroll set-scroll">
        <div className="cap">显示</div>
        <div className="modes" role="radiogroup" aria-label="显示模式">
          {MODES.map(([id, label, k]) => {
            const on = p.theme === id
            return (
              // biome-ignore lint/a11y/useSemanticElements: V9 thumbnail cards, a radio group of buttons
              <button
                type="button"
                key={id}
                className={`mode ${on ? "on" : ""}`}
                role="radio"
                aria-checked={on}
                onClick={() => setPrefs({ theme: id })}
              >
                <span className={`thumb ${k}`}>
                  {k === "sys" ? (
                    <>
                      <Half k="l" />
                      <Half k="d" />
                    </>
                  ) : (
                    <Half k={k} />
                  )}
                </span>
                {label}
                <span className="rad">{on ? <Ico n="check" /> : null}</span>
              </button>
            )
          })}
        </div>
        <div className="cap">强调色</div>
        <div className="accs" role="radiogroup" aria-label="强调色">
          {Object.entries(THEMES).map(([id, t]) => {
            const on = p.accent === id
            return (
              // biome-ignore lint/a11y/useSemanticElements: V9 colour swatches, a radio group of buttons
              <button
                type="button"
                key={id}
                className={`accopt ${on ? "on" : ""}`}
                role="radio"
                aria-checked={on}
                style={{
                  ["--p1" as string]: t.preview,
                  ["--p2" as string]: t.light.on,
                }}
                onClick={() => setPrefs({ accent: id })}
              >
                <span className="sw-dot">
                  <Ico n="check" />
                </span>
                <span className="acc-n">{t.name}</span>
              </button>
            )
          })}
        </div>
        <div className="cap">预览</div>
        <div className="preview" aria-hidden="true">
          <div className="msg in">周末可以一起讨论首页方案吗？</div>
          <div className="msg out">可以，周六下午见</div>
          <div className="pv-row">
            <span className="link">#课程项目</span>
            <span className="sw on">
              <span className="knob" />
            </span>
            <span className="btn tinted sm">加入</span>
            <span className="btn primary sm">邀请协作</span>
          </div>
        </div>
        <div className="cap" />
        <div className="glist set">
          <TRow
            t="动态效果"
            sub={
              sysReduce
                ? "系统已开启「减弱动态效果」，Tiros 会跟随系统"
                : undefined
            }
            on={p.motion && !sysReduce}
            disabled={sysReduce}
            onChange={(v) => setPrefs({ motion: v })}
          />
          <TRow
            t="大号聊天文字"
            sub="聊天里的消息文字大一号"
            on={p.textSize === 1}
            onChange={(v) => setPrefs({ textSize: v ? 1 : 0 })}
          />
        </div>
        <p className="foot">外观设置只保存在这台设备上。</p>
      </div>
    </>
  )
}
