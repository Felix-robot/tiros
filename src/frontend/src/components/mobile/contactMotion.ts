import { flushSync } from "react-dom"

// Keep the chat visible under the expanding contact card, including its scroll position.
let finish: (() => void) | undefined
export function stopContactMotion() {
  finish?.()
}
export function morphContact(commit: () => void, target: string) {
  const stage = document.querySelector<HTMLElement>(".ti-app")
  const surface = stage?.querySelector<HTMLElement>(".ti-surface")
  if (!stage || !surface || !surface.animate) return false
  const opening = target === "contact"
  const from = surface.querySelector<HTMLElement>(
    opening
      ? ".chat-peer .person-avatar"
      : ".contact-profile [data-person] .person-avatar",
  )
  if (!from || (!opening && target !== "thread")) return false
  const start = from.getBoundingClientRect(),
    area = surface.getBoundingClientRect()
  const snapshot = surface.cloneNode(true) as HTMLElement
  snapshot.inert = true
  snapshot.setAttribute("aria-hidden", "true")
  snapshot.classList.add("motion-snapshot")
  const scroll = surface.querySelector(".ti-scroll")?.scrollTop ?? 0
  const avatar = from.cloneNode(true) as HTMLElement
  flushSync(commit)
  const to = surface.querySelector<HTMLElement>(
    opening
      ? ".contact-profile [data-person] .person-avatar"
      : ".chat-peer .person-avatar",
  )
  if (!to) return true
  stage.append(snapshot)
  const copiedScroll = snapshot.querySelector(".ti-scroll")
  if (copiedScroll) copiedScroll.scrollTop = scroll
  const end = to.getBoundingClientRect(),
    anchor = opening ? start : end
  const copyAvatar = snapshot.querySelector<HTMLElement>(
    opening
      ? ".chat-peer .person-avatar"
      : ".contact-profile [data-person] .person-avatar",
  )
  if (copyAvatar) copyAvatar.style.visibility = "hidden"
  to.style.visibility = "hidden"
  Object.assign(avatar.style, {
    position: "absolute",
    zIndex: "8",
    pointerEvents: "none",
    left: start.left - area.left + "px",
    top: start.top - area.top + "px",
    width: start.width + "px",
    height: start.height + "px",
    transformOrigin: "top left",
  })
  stage.append(avatar)
  Object.assign(snapshot.style, { zIndex: opening ? "0" : "5" })
  const originalPosition = surface.style.position,
    originalZ = surface.style.zIndex
  surface.style.position = "relative"
  surface.style.zIndex = "1"
  const layer = opening ? surface : snapshot
  const small =
    "inset(" +
    (anchor.top - area.top) +
    "px " +
    (area.right - anchor.right) +
    "px " +
    (area.bottom - anchor.bottom) +
    "px " +
    (anchor.left - area.left) +
    "px round " +
    anchor.width / 2 +
    "px)"
  const frames = [
    { clipPath: small },
    { clipPath: "inset(0px 0px 0px 0px round 0px)" },
  ]
  const reveal = layer.animate(opening ? frames : frames.reverse(), {
    duration: opening ? 420 : 335,
    easing: opening
      ? "cubic-bezier(.17,.83,.21,1)"
      : "cubic-bezier(.42,.02,.68,1)",
    fill: "both",
  })
  const fly = avatar.animate(
    [
      { transform: "none" },
      {
        transform:
          "translate(" +
          (end.x - start.x) +
          "px," +
          (end.y - start.y) +
          "px) scale(" +
          end.width / start.width +
          "," +
          end.height / start.height +
          ")",
      },
    ],
    {
      duration: opening ? 460 : 350,
      easing: "cubic-bezier(.2,.94,.26,1.08)",
      fill: "both",
    },
  )
  function cleanup() {
    finish = undefined
    reveal.cancel()
    fly.cancel()
    snapshot.remove()
    avatar.remove()
    to!.style.visibility = ""
    surface!.style.position = originalPosition
    surface!.style.zIndex = originalZ
  }
  finish = cleanup
  Promise.all([reveal.finished, fly.finished])
    .then(() => {
      if (finish === cleanup) cleanup()
    })
    .catch(() => {})
  return true
}
