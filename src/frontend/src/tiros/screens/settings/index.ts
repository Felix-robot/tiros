/* Screens of this group: 设置 and its pages, 帮助中心, 管理后台. Each entry: route name → component
   (see core/nav.tsx ScreenDef). V9's photos and sound pages are left out (nothing on the web to set there), and
   helpsearch is merged into help. */
import { defineScreens } from "../../core/nav"
import { AccountScreen } from "./Account"
import { HelpArtScreen, HelpCatScreen, HelpScreen } from "./Help"
import { LookScreen } from "./Look"
import { OpenApiScreen } from "./OpenApi"
import { NotifScreen, PermsScreen } from "./Perms"
import { BlockedScreen, PrivacyScreen } from "./Privacy"
import { AdminScreen, SettingsScreen } from "./Settings"
import { AboutScreen, StorageScreen } from "./Storage"

const set = () => "set-scr"
const help = () => "help-scr"

defineScreens({
  settings: { C: SettingsScreen, cls: set },
  account: { C: AccountScreen, cls: set },
  look: { C: LookScreen, cls: set },
  privacy: { C: PrivacyScreen, cls: set },
  blocked: { C: BlockedScreen, cls: set },
  perms: { C: PermsScreen, cls: set },
  notif: { C: NotifScreen, cls: set },
  storage: { C: StorageScreen, cls: set },
  about: { C: AboutScreen, cls: set },
  help: { C: HelpScreen, cls: help },
  helpcat: { C: HelpCatScreen, cls: help },
  helpart: { C: HelpArtScreen, cls: help },
  admin: { C: AdminScreen, cls: set },
  openapi: { C: OpenApiScreen, cls: set },
})
