/* /terms and /privacy: the same text as the in-app sheets, readable without an account. */

import { Hdr, TitlePill } from "../core/kit"
import { TirosSurface } from "../core/surface"
import { LegalBody } from "./legal"

export function LegalPage({ kind }: { kind: "terms" | "privacy" }) {
  return (
    <TirosSurface>
      <div id="stage">
        <section className="screen">
          <Hdr
            c={<TitlePill t={kind === "terms" ? "用户协议" : "隐私政策"} />}
          />
          <div className="scroll">
            <LegalBody kind={kind} />
          </div>
        </section>
      </div>
    </TirosSurface>
  )
}
