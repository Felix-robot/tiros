/* Tiros assistant group: the agent conversation (root tab), the agent page, its look, memory, persona and records. */
import "./tiros-agent.css"
import { defineScreens } from "../../core/nav"
import { AgentScreen, BotEditScreen } from "./AgentScreen"
import { MemEditScreen, MemoryScreen, RoleScreen } from "./MemoryScreen"
import { RecordsScreen } from "./RecordsScreen"
import { TirosScreen } from "./TirosScreen"

defineScreens({
  tiros: { C: TirosScreen, cls: () => "tiros-scr", bottom: true },
  agent: { C: AgentScreen, cls: () => "agent-scr" },
  botedit: { C: BotEditScreen, cls: () => "be-scr" },
  memory: { C: MemoryScreen },
  memedit: { C: MemEditScreen },
  role: { C: RoleScreen },
  records: { C: RecordsScreen, cls: () => "records-scr" },
})
