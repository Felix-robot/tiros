/* 我的二维码 ({n:"qr"}): a card with my name, Tiros 号 and a QR code that opens my page (`/?profile=<handle>`);
   save it as a PNG, share the link, or scan someone else's. Drawing, saving and the scanner come from the messages
   group (screens/msgs/qr.tsx and join.tsx), so both QR pages look and read the same. */
import { useMe, useMyProfile } from "../../api/me"
import { Ico } from "../../core/icons"
import { Av, Blank, Circle, Loading, NavBar } from "../../core/kit"
import { openMenu, toast } from "../../core/layers"
import { useNav } from "../../core/nav"
import { openScanner } from "../msgs/join"
import { QrSvg, saveQr } from "../msgs/qr"
import { openShare } from "../msgs/share"
import { profileLink } from "./people"

export function QrScreen() {
  const me = useMe()
  const nav = useNav()
  const prof = useMyProfile()
  const handle = prof.data?.handle ?? ""
  const link = handle ? profileLink(handle) : ""
  const copy = () =>
    void navigator.clipboard?.writeText(link).then(
      () => toast("链接已复制", "check"),
      () => toast("复制失败，请手动复制链接"),
    )
  const share = () =>
    openShare({
      kind: "profile",
      id: handle,
      title: me.name,
      sub: `@${handle}`,
      link,
    })

  return (
    <>
      <NavBar
        t="我的二维码"
        right={
          handle ? (
            <Circle
              icon="more"
              label="更多"
              menu
              onClick={(el) =>
                openMenu(el, [
                  { icon: "share", label: "分享主页", onClick: share },
                  { icon: "link", label: "复制主页链接", onClick: copy },
                ])
              }
            />
          ) : undefined
        }
      />
      <div className="scroll qr-scroll">
        {prof.isPending ? (
          <Loading />
        ) : !handle ? (
          <Blank title="还没有 Tiros 号">
            设置 Tiros 号后，别人扫你的二维码就能打开你的主页。{" "}
            <button
              type="button"
              className="link"
              onClick={() => void nav.push({ n: "editme" })}
            >
              去设置
            </button>
          </Blank>
        ) : (
          <>
            <div className="qr-page">
              <div className="qr-who">
                <Av
                  name={me.name}
                  id={me.id}
                  src={me.avatarUrl}
                  cls="lg"
                  self
                />
                <span>
                  <b>{me.name}</b>
                  <small>
                    Tiros 号 {handle}
                    {me.institution ? ` · ${me.institution}（自填）` : ""}
                  </small>
                </span>
              </div>
              <div className="qr-box">
                <QrSvg text={link} size={248} />
              </div>
              <p className="qr-hint">用 Tiros 扫一扫，打开我的主页</p>
            </div>
            <div className="qr-acts">
              <button
                type="button"
                className="btn gray"
                onClick={() => saveQr(link, `${me.name}-二维码.png`, me.name)}
              >
                <Ico n="download" />
                保存图片
              </button>
              <button
                type="button"
                className="btn gray"
                onClick={() => openScanner()}
              >
                <Ico n="scan" />
                扫一扫
              </button>
              <button type="button" className="btn primary" onClick={share}>
                <Ico n="share" />
                分享
              </button>
            </div>
          </>
        )}
      </div>
    </>
  )
}
