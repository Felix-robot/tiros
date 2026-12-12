/* Screens of this group: 我 (the fourth tab), 通知 (notifs, the bell on 我), 找人 (csearch), profiles (mine and others'), follows
   (关注 / 粉丝 / 互相关注), my QR code, and the profile
   editors (资料, 三板块, 「Tiros 眼中的你」). Each entry: route name → component (see core/nav.tsx ScreenDef). */
import { defineScreens } from "../../core/nav"
import { CardsScreen } from "./Cards"
import { ContactSearchScreen, ContactsScreen } from "./Contacts"
import { EditMeScreen } from "./EditMe"
import { FollowsScreen } from "./Follows"
import { InsightsScreen } from "./Insights"
import { MineScreen } from "./Mine"
import { NotifsScreen } from "./Notifs"
import { PlanScreen } from "./Plan"
import { MeScreen, PersonScreen } from "./Profile"
import { QrScreen } from "./Qr"
import { ContactRequestsScreen } from "./Requests"

defineScreens({
  mine: { C: MineScreen, cls: () => "set-scr mine-scr" },
  contacts: { C: ContactsScreen, cls: () => "contacts-scr" },
  csearch: { C: ContactSearchScreen, cls: () => "srch-scr" },
  person: { C: PersonScreen, cls: () => "prof" },
  me: { C: MeScreen, cls: () => "prof" },
  editme: { C: EditMeScreen },
  cards: { C: CardsScreen, cls: () => "set-scr" },
  insights: { C: InsightsScreen, cls: () => "set-scr" },
  follows: { C: FollowsScreen, cls: () => "follows-scr" },
  qr: { C: QrScreen },
  plan: { C: PlanScreen, cls: () => "set-scr" },
  /* 12-12: 联系人 = 互相关注; nothing opens these two any more, kept for pages restored after an update */
  contactreqs: { C: ContactRequestsScreen, cls: () => "contacts-scr" },
  notifs: { C: NotifsScreen, cls: () => "notifs-scr" },
})
