import { newMobileId, type Pocket, type Task, type ChatTurn } from "./model"

export const spaceTemplate = "我想创建一个关于…的空间"
export const spaceIntent =
  /^(?:(?:我想要?|我要|请|麻烦|帮我|给我|想要?)\s*)*(?:创建|新建|建立|做|建)[^。！？!?]{0,100}?空间/u

export function spaceNameFromPrompt(text: string): string {
  const quoted = text.match(/[「“《](.+?)[」”》]/u)?.[1]
  const subject = text
    .replace(/^(?:(?:我想要?|我要|请|麻烦|帮我|给我|想要?)\s*)*(?:创建|新建|建立|做|建)(?:一个|个)?(?:关于|用来|用于)?/u, "")
    .replace(/(?:的)?空间.*$/u, "")
    .trim()
  const name = (quoted || subject).trim().slice(0, 36)
  return name === "…" || name === "..." ? "" : name
}

export function taskPrompt(task: Task, p: Pocket) {
  switch (task.kind) {
    case "space":
      return "你想创建一个什么样的空间？"
    case "add":
      return "想添加谁？发给我联系人的名字或 ID。"
    case "group":
      return "群聊叫什么名字？"
    case "members":
      return (
        "想邀请谁？可选联系人：" +
        p.people
          .filter((x) => !x.group)
          .map((x) => x.name)
          .join("、")
      )
    case "clear":
    case "remove": {
      const name = p.people.find((x) => x.id === task.value)?.name ?? "该联系人"
      return (
        (task.kind === "clear"
          ? "清空与" + name + "的聊天记录"
          : "移除联系人「" + name + "」") + "？回复“确认”或“取消”。"
      )
    }
  }
}
export function turn(
  role: ChatTurn["role"],
  content: string,
  link?: ChatTurn["link"],
): ChatTurn {
  return { id: newMobileId(), role, content, time: Date.now(), link }
}
export function answer(p: Pocket, task: Task, text: string): Pocket {
  const turns = [...p.turns, turn("user", text)]
  function reply(
    content: string,
    changes: Partial<Pocket> = {},
    link?: ChatTurn["link"],
  ) {
    return {
      ...p,
      pending: null,
      ...changes,
      turns: [...turns, turn("assistant", content, link)],
    }
  }
  if (/^(取消|算了|不用了)[。！!]?$/u.test(text)) return reply("好，已取消。")
  const id = newMobileId()
  if (task.kind === "space") {
    const clean = text
      .replace(
        /^(?:(?:我想要?|我要|请|麻烦|帮我|给我|想要?)\s*)*(?:创建|新建|建立|做|建)?(?:一个|个)?(?:关于|用来|用于)?/u,
        "",
      )
      .trim()
    const pieces = clean
      .split(/[，。；;\n]|(?:用来|用于|包括|包含)/u)
      .map((x) => x.trim())
      .filter(Boolean)
    const named = text.match(/[「“《](.+?)[」”》]/u)?.[1]
    const topic = pieces
      .map((piece) =>
        piece
          .replace(/(?:的)?空间(?:叫做|叫|名为)?/u, "")
          .replace(/^(?:关于|用来|用于)/u, "")
          .trim(),
      )
      .find(Boolean)
    const name = (named || topic || "").trim().slice(0, 36)
    if (!name || name === "…" || name === "...") return p
    const sections = [
      ...new Set(
        pieces
          .slice(1)
          .flatMap((x) => x.split(/[、，]/u))
          .map((x) => x.trim())
          .filter(Boolean),
      ),
    ]
    return reply(
      "已创建「" + name + "」。",
      { spaces: [...p.spaces, { id, name, description: text, sections }] },
      { name: "space", id },
    )
  }
  if (task.kind === "clear" || task.kind === "remove") {
    if (!/^(确认|确定)[。！!]?$/u.test(text))
      return reply(taskPrompt(task, p), { pending: task })
    const people =
      task.kind === "clear"
        ? p.people.map((x) => (x.id === task.value ? { ...x, notes: [] } : x))
        : p.people.filter((x) => x.id !== task.value)
    return reply(
      task.kind === "clear" ? "聊天记录已清空。" : "联系人已移除。",
      { people },
    )
  }
  if (task.kind === "group") {
    if (!p.people.some((x) => !x.group))
      return reply("先添加一位联系人，再邀请对方加入群聊。")
    const pending: Task = { kind: "members", value: text.slice(0, 100) }
    return reply(taskPrompt(pending, p), { pending })
  }
  const group = task.kind === "members"
  const members = group
    ? p.people.filter((x) => !x.group && text.includes(x.name)).map((x) => x.id)
    : undefined
  if (group && !members?.length)
    return reply(taskPrompt(task, p), { pending: task })
  const name = (group ? task.value! : text).slice(0, 100)
  return reply(
    group ? "群聊已创建。" : "已添加「" + name + "」。",
    {
      people: [
        { id, name, group: members, color: p.people.length % 4, notes: [] },
        ...p.people,
      ],
    },
    { name: "thread", id },
  )
}
