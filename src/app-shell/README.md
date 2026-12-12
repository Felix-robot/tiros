# Tiros App 外壳（Capacitor 7）

安卓 / iOS 安装包只是一个外壳：打开后加载 `https://tiro.tryalook.cn`（远程 URL 模式）。
网页发版（`ops/hotdeploy.sh`）后，App 里下次打开就是新版，**不用重新发 App**。只有改了下面「原生部分」才需要重新打包。

| 项目 | 值 |
|---|---|
| 包名 / Bundle ID | `cn.tryalook.tiros` |
| 名字 | Tiros |
| 品牌底色 | `#F7F7F5`（暗色 `#0E0E10`） |
| 图标来源 | `../frontend/public/icons/maskable-512.png`、`icon-512.png` |
| 安卓最低版本 | Android 6（minSdk 23），target 35 |
| iOS 最低版本 | 14.0，只支持 iPhone、竖屏 |

## 原生部分做了什么

- **离线页**：打不开网站时显示 `www/offline.html`（「网络不太好 / 点我重试」，联网后自动重试）。由 `server.errorPath` 控制。
- **返回键（安卓）**：`MainActivity.java`。网页能后退就后退（Tiros 前端用 history 管二级页和弹层），到根页面退到桌面（`moveTaskToBack`，不杀进程）。
- **外链**：不是 `tiro.tryalook.cn` 的链接一律交给系统浏览器（Capacitor 默认行为）。
- **深度链接**：`https://tiro.tryalook.cn/*`。安卓 `AndroidManifest.xml` 的 `autoVerify` intent-filter + `MainActivity.openDeepLink`；iOS `App.entitlements`（`applinks:tiro.tryalook.cn`）+ `AppDelegate.swift`。需要服务器放验证文件，见下文。
- **上传和拍照**：安卓声明 `CAMERA`（选图时可拍照，用时才弹授权）；iOS 的相机、相册、麦克风授权说明是中文（`Info.plist`）。
- **状态栏**：默认浅底深字（`#F7F7F5`）。跟随 App 内暗色主题需要网页端钩子 `frontend/src/platform/appShell.ts`，在 `frontend/src/main.tsx` 顶部加一行 `import "./platform/appShell"` 即可（还没加，由前端负责人加）。它还会给 `<html>` 加 `data-shell="app"`，以后 App 里要隐藏谷歌登录、「添加到主屏幕」等可以用它判断。
- **启动图、图标**：`assets/` 下的源图由 `scripts/make_assets.mjs` 生成，再 `npm run assets` 生成各尺寸（已生成并提交在 android/ios 目录里）。
- **UA**：App 里的请求 User-Agent 末尾带 `TirosApp/1.0 (Android)` / `TirosApp/1.0 (iOS)`，后端可据此统计。

## 构建命令

先决条件：Node ≥ 20。安卓要 JDK 21 + Android SDK（platform 35、build-tools 35）；iOS 要 Mac + Xcode 16 + CocoaPods。

```bash
cd app-shell
npm ci
npx cap sync            # 把 capacitor.config.json、www/ 同步到 android/ 和 ios/（没有 SDK 也能跑）
```

安卓 release APK（签名见下）：

```bash
# Linux / Mac
export TIROS_KEYSTORE_PROPS=/path/to/keystore.properties
cd android && ./gradlew assembleRelease -PtirosVersionCode=1 -PtirosVersionName=1.0.0
# 产物：android/app/build/outputs/apk/release/app-release.apk
# 上架应用商店用 AAB：./gradlew bundleRelease（产物在 app/build/outputs/bundle/release/）
```

Windows 用 `gradlew.bat`，环境变量用 `$env:TIROS_KEYSTORE_PROPS="E:\Workspace\Tiros\keystore\keystore.properties"`。完整步骤（含装 JDK、SDK、生成密钥）见 `~/work/tiros/docs/codex_build_android.md`。

`keystore.properties` 格式（**不进仓库**，`.gitignore` 已排除 `*.jks` 和这个文件）：

```
storeFile=E:/Workspace/Tiros/keystore/tiros-release.jks
storePassword=...
keyAlias=tiros
keyPassword=...
```

iOS：

```bash
npx cap sync ios        # Mac 上会自动 pod install
npx cap open ios        # 用 Xcode 打开，选 Team，Product → Archive → 上传 TestFlight
```

每次发新安装包都要把 `versionCode` 加 1（安卓）/ Build 号加 1（iOS）。

## 深度链接验证文件（要部署到服务器，还没部署）

| 文件 | 线上地址 | 内容 |
|---|---|---|
| `well-known/assetlinks.json` | `https://tiro.tryalook.cn/.well-known/assetlinks.json` | 把 `REPLACE_WITH_SHA256...` 换成 Codex 打包后报回的 SHA-256 指纹（`AB:CD:...` 大写冒号格式） |
| `well-known/apple-app-site-association` | `https://tiro.tryalook.cn/.well-known/apple-app-site-association`（无扩展名） | 把 `REPLACE_TEAMID` 换成苹果开发者账号的 Team ID |

两个都要 `Content-Type: application/json`、直接 200（不能重定向）。最省事的是在 `deploy/tiros-domain.caddy` 的站点块里、`reverse_proxy` 之前加（内容直接写在 Caddy 里，不用挂文件）：

```caddy
    handle /.well-known/assetlinks.json {
        header Content-Type application/json
        respond `[{"relation":["delegate_permission/common.handle_all_urls"],"target":{"namespace":"android_app","package_name":"cn.tryalook.tiros","sha256_cert_fingerprints":["<SHA-256>"]}}]` 200
    }
    handle /.well-known/apple-app-site-association {
        header Content-Type application/json
        respond `{"applinks":{"details":[{"appIDs":["<TEAMID>.cn.tryalook.tiros"],"components":[{"/":"/api/*","exclude":true},{"/":"/*"}]}]}}` 200
    }
```

`respond` 会直接结束请求，其他路径照旧走 `reverse_proxy`。也可以改成在 FastAPI 里加两个路由返回这两段 JSON。部署后自查：

```bash
curl -sI https://tiro.tryalook.cn/.well-known/assetlinks.json   # 200 + application/json
# 安卓装好后：adb shell pm get-app-links cn.tryalook.tiros       # 应显示 verified
```

## 已知限制

- **谷歌登录在 App 里用不了**：谷歌禁止在 WebView 里登录（disallowed_useragent），点了会跳系统浏览器，登录完留在浏览器。App 里先用邮箱验证码登录；iOS 上架还涉及「用了第三方登录就要提供苹果登录」的规定，建议 App 里隐藏谷歌登录（用 `data-shell="app"` 判断）。
- **远程 URL 模式上架风险**：苹果审核 4.2「最低功能」会拒纯网页壳，需要配合推送、相机、分享、深度链接等原生能力，见 `docs/ios_testflight.md`。
- 本机（WSL）没有安卓 SDK / Xcode，只验证了 `npx cap sync` 和配置文件格式，没有实际编译过安装包。
