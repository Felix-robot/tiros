/* Screens of the messages group. Each entry: route name → component (see core/nav.tsx ScreenDef).
   New routes owned here: invite (群二维码, id = community id) and msearch (搜索聊天记录, p: {target?, title?});
   群工具 announce / broadcast / teams / teamcard / teamstats (id = community id, org.tsx). */
import { defineScreens } from "../../core/nav"
import { BriefScreen } from "./brief"
import { ChatScreen } from "./chat"
import {
  ChatInfoScreen,
  GroupScreen,
  InviteScreen,
  ManageScreen,
  MembersScreen,
} from "./group"
import { JoinCodeScreen } from "./join"
import { JoinedScreen, MsgsScreen } from "./list"
import {
  AnnounceScreen,
  BroadcastScreen,
  TeamCardScreen,
  TeamStatsScreen,
  TeamsScreen,
} from "./org"
import { PickUsersScreen } from "./pick"
import { ReportScreen } from "./report"
import { MsgSearchScreen } from "./search"
import { BotSkillsScreen } from "./skills"

defineScreens({
  msgs: { C: MsgsScreen, cls: () => "msgs-scr" },
  chat: { C: ChatScreen, cls: () => "chat", bottom: true },
  chatinfo: { C: ChatInfoScreen, cls: () => "set-scr" },
  group: { C: GroupScreen, cls: () => "info" },
  members: { C: MembersScreen, cls: () => "members-scr" },
  manage: { C: ManageScreen },
  invite: { C: InviteScreen },
  joined: { C: JoinedScreen },
  joincode: { C: JoinCodeScreen, cls: () => "info" },
  pickusers: { C: PickUsersScreen, cls: () => "pick-scr" },
  report: { C: ReportScreen, cls: () => "set-scr" },
  msearch: { C: MsgSearchScreen },
  brief: { C: BriefScreen, cls: () => "info" },
  announce: { C: AnnounceScreen, cls: () => "set-scr" },
  broadcast: { C: BroadcastScreen, cls: () => "set-scr" },
  teams: { C: TeamsScreen, cls: () => "set-scr" },
  teamcard: { C: TeamCardScreen, cls: () => "set-scr" },
  teamstats: { C: TeamStatsScreen, cls: () => "set-scr" },
  skills: { C: BotSkillsScreen, cls: () => "set-scr" },
})
