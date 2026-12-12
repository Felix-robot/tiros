import {
  ArrowDown,
  ArrowUp,
  BookOpen,
  Compass,
  Check,
  Folder,
  GripVertical,
  Handshake,
  ListChecks,
  MessageCircle,
  MessagesSquare,
  Minus,
  Pencil,
  Plus,
  Settings,
} from "lucide-react"
import { useRef, useState, type PointerEvent, type CSSProperties } from "react"
import type { Pocket } from "./model"

export function navItems(p: Pocket) {
  return [
    { id: "pa", name: "PA", Icon: MessageCircle },
    { id: "discover", name: "发现", Icon: Compass },
    { id: "market", name: "供需", Icon: Handshake },
    { id: "social", name: "社交", Icon: MessagesSquare },
    ...p.spaces.map((s) => ({
      id: s.id,
      name: s.name,
      Icon: /读|书|笔记/.test(s.name)
        ? BookOpen
        : /计划|清单|任务/.test(s.name)
          ? ListChecks
          : Folder,
    })),
  ]
}
type Props = { pocket: Pocket; active: string; open: (id: string) => void }
export function Dock({ pocket, active, open }: Props) {
  const entries = navItems(pocket)
  const items = pocket.dock.flatMap((id) => entries.filter((x) => x.id === id))
  if (!items.length) return null
  const index = items.findIndex((x) => x.id === active)
  return (
    <nav className="tab-wrap" aria-label="主导航">
      <div className="dock-scroll">
        <div
          className="ti-tabs"
          style={
            {
              "--count": items.length,
              "--index": index,
              "--selected": index < 0 ? 0 : 1,
            } as CSSProperties
          }
        >
          {items.map(({ id, name, Icon }) => (
            <button
              key={id}
              title={name}
              aria-label={name}
              aria-current={active === id ? "page" : undefined}
              onClick={() => open(id)}
            >
              <Icon />
            </button>
          ))}
        </div>
      </div>
    </nav>
  )
}
export function DrawerNav({
  pocket,
  active,
  open,
  change,
  create,
  settings,
}: Props & {
  change: (ids: string[]) => void
  create: () => void
  settings: () => void
}) {
  const items = navItems(pocket)
  const [editing, edit] = useState(false)
  const [drag, setDrag] = useState("")
  const [over, setOver] = useState<string | null>(null)
  const scroll = useRef<HTMLDivElement>(null)
  const rows = pocket.dock.flatMap((id) => items.filter((x) => x.id === id))
  const available = items.filter((x) => !pocket.dock.includes(x.id))
  function move(id: string, before: string) {
    if (id === before) return
    const next = pocket.dock.filter((x) => x !== id)
    const i = next.indexOf(before)
    next.splice(i === -1 ? next.length : i, 0, id)
    change(next)
  }
  function slot(e: PointerEvent) {
    return (
      document
        .elementFromPoint(e.clientX, e.clientY)
        ?.closest<HTMLElement>("[data-slot]")?.dataset.slot ?? null
    )
  }
  function handle(id: string) {
    return (
      <button
        className="drag-handle"
        aria-label={"拖动" + items.find((x) => x.id === id)?.name}
        onPointerDown={(e) => {
          e.currentTarget.setPointerCapture(e.pointerId)
          setDrag(id)
        }}
        onPointerMove={(e) => {
          if (!e.currentTarget.hasPointerCapture(e.pointerId)) return
          const box = scroll.current?.getBoundingClientRect()
          if (box && e.clientY < box.top + 40) scroll.current?.scrollBy(0, -16)
          if (box && e.clientY > box.bottom - 40)
            scroll.current?.scrollBy(0, 16)
          setOver(slot(e))
        }}
        onPointerUp={(e) => {
          const target = slot(e)
          if (target !== null) move(id, target)
          setDrag("")
          setOver(null)
        }}
        onLostPointerCapture={() => {
          setDrag("")
          setOver(null)
        }}
      >
        <GripVertical size={17} />
      </button>
    )
  }
  return (
    <>
      <div className="drawer-nav" ref={scroll}>
        <div className="drawer-caption">
          导航
          <button
            aria-label={editing ? "完成编辑" : "编辑导航"}
            aria-pressed={editing}
            onClick={() => edit(!editing)}
          >
            {editing ? <Check /> : <Pencil />}
          </button>
        </div>
        <div className="pin-zone" aria-label="导航放置区">
          {rows.map(({ id, name, Icon }, i) => (
            <div
              key={id}
              className={"nav-row" + (over === id ? " drop-before" : "")}
              data-slot={id}
            >
              <button
                className="nav-link"
                aria-current={id === active ? "page" : undefined}
                onClick={() => open(id)}
              >
                <Icon />
                {name}
              </button>
              {editing && (
                <>
                  <button
                    aria-label={"移除" + name}
                    onClick={() => change(pocket.dock.filter((x) => x !== id))}
                  >
                    <Minus />
                  </button>
                  {i > 0 && (
                    <button
                      aria-label={"上移" + name}
                      onClick={() => move(id, rows[i - 1].id)}
                    >
                      <ArrowUp />
                    </button>
                  )}
                  {i < rows.length - 1 && (
                    <button
                      aria-label={"下移" + name}
                      onClick={() => move(id, rows[i + 2]?.id ?? "")}
                    >
                      <ArrowDown />
                    </button>
                  )}
                  {handle(id)}
                </>
              )}
            </div>
          ))}
          <div
            data-slot=""
            className={
              "drop-end" +
              (drag || !rows.length ? " shown" : "") +
              (over === "" ? " targeted" : "")
            }
            aria-label="放到末尾"
          >
            {(drag || !rows.length) && <Plus size={16} />}
          </div>
        </div>
        {available.length > 0 && (
          <div className="drawer-caption shelf-caption">可添加</div>
        )}
        {available.map(({ id, name, Icon }) => (
          <div key={id} className="nav-row">
            <button className="nav-link" onClick={() => open(id)}>
              <Icon />
              {name}
            </button>
            {editing && (
              <button aria-label={"固定" + name} onClick={() => move(id, "")}>
                <Plus />
              </button>
            )}
            {handle(id)}
          </div>
        ))}
      </div>
      <div className="drawer-foot">
        <button onClick={create}>
          <Plus size={18} />
          创建群聊或社区
        </button>
        <button onClick={settings} aria-label="设置">
          <Settings size={19} />
        </button>
      </div>
    </>
  )
}
