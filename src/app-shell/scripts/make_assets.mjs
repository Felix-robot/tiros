// 从 ../frontend/public/icons 生成 capacitor-assets 需要的源图（assets/），再运行 npm run assets
import sharp from "sharp"
const SRC = "../frontend/public/icons"
const BG = "#F7F7F5", BG_DARK = "#0E0E10"
const mask = `${SRC}/maskable-512.png`
await sharp(mask).resize(1024, 1024).png().toFile("assets/icon-only.png")
// 自适应图标前景：把 maskable 缩到 84% 居中（启动器只露出中间约 67%，正好对上 maskable 的 80% 安全区）
const fg = await sharp(mask).resize(860, 860).png().toBuffer()
await sharp({ create: { width: 1024, height: 1024, channels: 4, background: BG } })
  .composite([{ input: fg, gravity: "center" }]).png().toFile("assets/icon-foreground.png")
await sharp({ create: { width: 1024, height: 1024, channels: 4, background: BG } }).png().toFile("assets/icon-background.png")
const round = Buffer.from('<svg width="560" height="560"><rect width="560" height="560" rx="124" ry="124"/></svg>')
const logo = await sharp(`${SRC}/icon-512.png`).resize(560, 560).composite([{ input: round, blend: "dest-in" }]).png().toBuffer()
for (const [name, bg] of [["splash.png", BG], ["splash-dark.png", BG_DARK]]) {
  await sharp({ create: { width: 2732, height: 2732, channels: 4, background: bg } })
    .composite([{ input: logo, gravity: "center" }]).png().toFile(`assets/${name}`)
}
console.log("assets ok")
