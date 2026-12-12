import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ChevronRight, HandHelping, HeartHandshake, Pencil, Rocket, Star, X } from "lucide-react"
import { useState, type ReactNode } from "react"
import {
  PersonaService,
  type CanOfferBoard,
  type DoingBoard,
  type HelpWantedBoard,
  type ProfileCards,
  type ProfileInsightPublic,
} from "@/client"
import { Top } from "./Controls"
import {
  boards,
  boardSummary,
  cardsEmpty,
  insightGroups,
  offerLists,
  toggleFeatured,
  toggleTag,
  visibilityName,
  type Board,
} from "./personaCards"
import { problemDetail } from "./problem"

const boardIcon = { doing: Rocket, help: HandHelping, offer: HeartHandshake }
const statuses = ["探索方向", "寻找想法", "组建团队", "已有项目"] as const
const progresses = ["想法", "验证中", "开发中", "已上线"] as const
const helpOptions = ["找合伙人", "招募成员", "找用户", "求建议", "求资源"] as const

export function useMyCards(owner: string) {
  return useQuery({
    queryKey: ["persona-cards", owner],
    queryFn: async () => (await PersonaService.getMyCards()).data,
  })
}

// Read-only board content, shared by the owner's detail page and other people's pages.
export function BoardDetails({ cards, board, hideEmpty = false }: {
  cards: ProfileCards | null | undefined; board: Board; hideEmpty?: boolean
}) {
  const doing = cards?.doing
  const help = cards?.help_wanted
  const rows: [string, ReactNode][] = board === "doing" ? [
    ["创业状态", doing?.status], ["当前项目", doing?.project], ["项目进度", doing?.progress], ["我的角色", doing?.role],
  ] : board === "help" ? [
    ["需要", help?.options?.join("、")], ["补充说明", help?.note],
  ] : offerLists.map(({ key, label }) => [label, cards?.can_offer?.[key]?.length
    ? <ul key={key}>{cards.can_offer[key]!.map((item, index) => <li key={index}>
      {item.url ? <a href={item.url} target="_blank" rel="noreferrer noopener">{item.text}</a> : item.text}
    </li>)}</ul> : null])
  return <dl className="persona-board-details">
    {rows.filter(([, value]) => !hideEmpty || value).map(([label, value]) => <div key={label}>
      <dt>{label}</dt><dd>{value || "未填写"}</dd>
    </div>)}
  </dl>
}

export function BoardTiles({ cards, open }: { cards: ProfileCards | null | undefined; open?: (board: Board) => void }) {
  return <div className="persona-boards">
    {boards.map(({ id, title }) => {
      const Icon = boardIcon[id]
      const summary = boardSummary(cards, id)
      const body = <><Icon size={18} /><b>{title}</b><small>{summary || "未填写"}</small>{open && <ChevronRight size={15} />}</>
      return open
        ? <button key={id} type="button" onClick={() => open(id)}>{body}</button>
        : <div key={id}>{body}</div>
    })}
  </div>
}

function TagsSection({ owner, notify }: { owner: string; notify: (s: string) => void }) {
  const cache = useQueryClient()
  const [editing, setEditing] = useState(false)
  const [tags, setTags] = useState<string[]>([])
  const [featured, setFeatured] = useState<string[]>([])
  const [custom, setCustom] = useState("")
  const [problem, setProblem] = useState("")
  const mine = useQuery({
    queryKey: ["persona-tags", owner],
    queryFn: async () => (await PersonaService.getMyTags()).data,
  })
  const library = useQuery({
    queryKey: ["tag-library"], enabled: editing, staleTime: Infinity,
    queryFn: async () => (await PersonaService.getTagLibrary()).data,
  })
  const save = useMutation({
    mutationFn: async () => (await PersonaService.putMyTags({
      headers: mine.data ? { "If-Match": String(mine.data.version) } : undefined,
      body: { tags, featured },
    })).data,
    onSuccess: (saved) => {
      cache.setQueryData(["persona-tags", owner], saved)
      setEditing(false)
      setProblem("")
      notify("标签已保存")
    },
    onError: (error) => setProblem(problemDetail(error, "保存失败：每个标签最多 20 字，最多 10 个，请刷新后重试。")),
  })
  const max = library.data?.max_tags ?? 10
  const maxFeatured = library.data?.max_featured ?? 3
  function pick(tag: string) {
    const next = toggleTag(tags, featured, tag, max)
    if (!next) { setProblem(`最多选 ${max} 个标签`); return }
    setProblem("")
    setTags(next.tags)
    setFeatured(next.featured)
  }
  function star(tag: string) {
    const next = toggleFeatured(featured, tag, maxFeatured)
    if (!next) { setProblem(`代表标签最多 ${maxFeatured} 个`); return }
    setProblem("")
    setFeatured(next)
  }
  const shown = mine.data ? [...mine.data.featured, ...mine.data.tags.filter((tag) => !mine.data.featured.includes(tag))] : []
  return <section className="persona-section">
    <div className="persona-head">
      <h2>标签</h2>
      {!editing && mine.data && <button type="button" onClick={() => {
        setTags(mine.data.tags)
        setFeatured(mine.data.featured)
        setProblem("")
        setEditing(true)
      }}>编辑</button>}
    </div>
    {mine.isError && <p className="problem" role="status">标签读取失败。<button type="button" onClick={() => void mine.refetch()}>重试</button></p>}
    {!editing && mine.data && (shown.length
      ? <div className="persona-tags">{shown.map((tag) => <span key={tag} className={mine.data.featured.includes(tag) ? "featured" : ""}>
        {mine.data.featured.includes(tag) && <Star size={11} />}{tag}</span>)}</div>
      : <button type="button" className="persona-empty" onClick={() => setEditing(true)}>还没有填写，去填写</button>)}
    {editing && <div className="persona-tag-editor">
      <p className="persona-note">已选 {tags.length}/{max} · 点星标设为代表标签（{featured.length}/{maxFeatured}），陌生人只看到代表标签。</p>
      <div className="persona-tags">
        {tags.map((tag) => <span key={tag} className={featured.includes(tag) ? "featured" : ""}>
          <button type="button" aria-label={featured.includes(tag) ? `取消代表标签 ${tag}` : `设为代表标签 ${tag}`}
            aria-pressed={featured.includes(tag)} onClick={() => star(tag)}><Star size={12} /></button>
          {tag}
          <button type="button" aria-label={`移除标签 ${tag}`} onClick={() => pick(tag)}><X size={12} /></button>
        </span>)}
        {!tags.length && <small>还没有选标签</small>}
      </div>
      {library.isLoading && <p className="persona-note">正在读取标签库…</p>}
      {library.data && ([["direction", "方向"], ["skill", "技能"], ["identity", "身份"]] as const).map(([key, label]) => <div key={key} className="persona-library">
        <h3>{label}</h3>
        <div className="persona-choices">{library.data[key].map((tag) => <button type="button" key={tag}
          aria-pressed={tags.some((item) => item.toLowerCase() === tag.toLowerCase())} onClick={() => pick(tag)}>{tag}</button>)}</div>
      </div>)}
      <form className="persona-custom-tag" onSubmit={(event) => {
        event.preventDefault()
        const tag = custom.trim().replace(/\s+/g, " ")
        if (!tag) return
        if (!tags.some((item) => item.toLowerCase() === tag.toLowerCase())) pick(tag)
        setCustom("")
      }}>
        <input aria-label="自定义标签" value={custom} maxLength={20} onChange={(event) => setCustom(event.target.value)} placeholder="自定义标签，最多 20 字" />
        <button type="submit" disabled={!custom.trim()}>添加</button>
      </form>
      <div className="persona-actions">
        <button type="button" onClick={() => { setEditing(false); setProblem("") }}>取消</button>
        <button type="button" className="primary" disabled={save.isPending} onClick={() => void save.mutateAsync()}>保存标签</button>
      </div>
    </div>}
    {problem && <p className="problem" role="alert">{problem}</p>}
  </section>
}

function InsightRow({ owner, item }: { owner: string; item: ProfileInsightPublic }) {
  const cache = useQueryClient()
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState(item.text)
  const [visibility, setVisibility] = useState(item.visibility)
  const [problem, setProblem] = useState("")
  const refresh = () => cache.invalidateQueries({ queryKey: ["persona-insights", owner] })
  const decide = useMutation({
    mutationFn: async (next: ProfileInsightPublic["visibility"]) => PersonaService.postDecideInsight({
      path: { insight_id: item.id }, headers: { "If-Match": String(item.version) }, body: { visibility: next },
    }),
    onSuccess: refresh,
    onError: (error) => setProblem(problemDetail(error, "操作失败，请刷新后重试。")),
  })
  const edit = useMutation({
    mutationFn: async () => PersonaService.patchInsight({
      path: { insight_id: item.id }, headers: { "If-Match": String(item.version) },
      body: { text: text.trim(), visibility: item.status === "CONFIRMED" ? visibility : undefined },
    }),
    onSuccess: async () => { setEditing(false); setProblem(""); await refresh() },
    onError: (error) => setProblem(problemDetail(error, "保存失败：每条最多 20 字，请修改后重试。")),
  })
  const remove = useMutation({
    mutationFn: async () => PersonaService.removeInsight({ path: { insight_id: item.id } }),
    onSuccess: refresh,
    onError: (error) => setProblem(problemDetail(error, "删除失败，请刷新后重试。")),
  })
  const busy = decide.isPending || edit.isPending || remove.isPending
  return <li className={item.status === "PENDING" ? "pending" : ""}>
    {editing ? <form onSubmit={(event) => { event.preventDefault(); if (text.trim()) void edit.mutateAsync() }}>
      <input aria-label="修改这条描述" value={text} maxLength={20} onChange={(event) => setText(event.target.value)} />
      {item.status === "CONFIRMED" && <select aria-label="谁可以看到" value={visibility}
        onChange={(event) => setVisibility(event.target.value as typeof visibility)}>
        {(["PUBLIC", "CONTACTS", "PRIVATE"] as const).map((value) => <option key={value} value={value}>{visibilityName[value]}</option>)}
      </select>}
      <div className="persona-insight-actions">
        <button type="button" onClick={() => { setEditing(false); setText(item.text); setVisibility(item.visibility) }}>取消</button>
        <button type="submit" disabled={busy || !text.trim()}>保存</button>
      </div>
    </form> : <>
      <p>{item.text}</p>
      <small>{item.status === "PENDING" ? "待确认 · 仅自己可见" : visibilityName[item.visibility]}</small>
      <div className="persona-insight-actions">
        {item.status === "PENDING" && <>
          <button type="button" disabled={busy} onClick={() => void decide.mutateAsync("PUBLIC")}>确认公开</button>
          <button type="button" disabled={busy} onClick={() => void decide.mutateAsync("CONTACTS")}>仅联系人</button>
          <button type="button" disabled={busy} onClick={() => void decide.mutateAsync("PRIVATE")}>仅自己可见</button>
        </>}
        <button type="button" disabled={busy} aria-label={`编辑「${item.text}」`} onClick={() => setEditing(true)}><Pencil size={13} /></button>
        <button type="button" disabled={busy} onClick={() => {
          if (window.confirm("删除这条？删除后不会再展示，Tiros 也不会再生成含义相同的描述。")) void remove.mutateAsync()
        }}>删除</button>
      </div>
    </>}
    {problem && <small className="problem" role="alert">{problem}</small>}
  </li>
}

function InsightsSection({ owner }: { owner: string }) {
  const insights = useQuery({
    queryKey: ["persona-insights", owner],
    queryFn: async () => (await PersonaService.getMyInsights()).data,
  })
  const items = insights.data?.items ?? []
  return <section className="persona-section persona-insights">
    <div className="persona-head">
      <h2>Tiros 眼中的你</h2>
      {(insights.data?.pending_count ?? 0) > 0 && <span className="persona-badge">有 {insights.data?.pending_count} 条待确认</span>}
    </div>
    {insights.isError && <p className="problem" role="status">读取失败。<button type="button" onClick={() => void insights.refetch()}>重试</button></p>}
    {insights.data?.hint && <p className="persona-note">{insights.data.hint}</p>}
    {insightGroups.map(({ category, title }) => {
      const group = items.filter((item) => item.category === category)
      return group.length > 0 && <div key={category}>
        <h3>{title}</h3>
        <ul className="persona-insight-list">{group.map((item) => <InsightRow key={`${item.id}-${item.version}`} owner={owner} item={item} />)}</ul>
      </div>
    })}
  </section>
}

// 个人主页 · 自己看到的三块：标签 → Tiros 眼中的你 → 三板块（产品文档 4.1 位置）。
export function PersonaSelf({ owner, openCard, notify }: {
  owner: string; openCard: (board: Board) => void; notify: (s: string) => void
}) {
  const cards = useMyCards(owner)
  return <div className="persona-self">
    <TagsSection owner={owner} notify={notify} />
    <InsightsSection owner={owner} />
    <section className="persona-section">
      <div className="persona-head">
        <h2>我的三板块</h2>
        {cards.data && <small>{cards.data.visibility === "PUBLIC" ? "所有人可见" : "仅自己可见"}</small>}
      </div>
      {cards.isError && <p className="problem" role="status">读取失败。<button type="button" onClick={() => void cards.refetch()}>重试</button></p>}
      {cards.data && cardsEmpty(cards.data) && <button type="button" className="persona-empty" onClick={() => openCard("doing")}>还没有填写，去填写</button>}
      {cards.data && <BoardTiles cards={cards.data} open={openCard} />}
    </section>
  </div>
}

function Choices<T extends string>({ label, options, value, multiple = false, change }: {
  label: string; options: readonly T[]; value: T[]; multiple?: boolean; change: (next: T[]) => void
}) {
  return <fieldset className="persona-field">
    <legend>{label}</legend>
    <div className="persona-choices">{options.map((option) => <button type="button" key={option} aria-pressed={value.includes(option)}
      onClick={() => change(value.includes(option) ? value.filter((item) => item !== option) : multiple ? [...value, option] : [option])}>{option}</button>)}</div>
  </fieldset>
}

function Counted({ label, value, max, change, area = false, placeholder }: {
  label: string; value: string; max: number; change: (s: string) => void; area?: boolean; placeholder?: string
}) {
  const head = <span>{label}<small className={value.length > max ? "over" : ""}>{value.length}/{max}</small></span>
  return area
    ? <label className="field-label">{head}<textarea value={value} onChange={(event) => change(event.target.value)} placeholder={placeholder} /></label>
    : <label className="field-label">{head}<input value={value} onChange={(event) => change(event.target.value)} placeholder={placeholder} /></label>
}

// 点开某个板块：看详情，再点「编辑」修改（低保真图「点击后查看详情」）。
export function PersonaCardPage({ owner, board, back }: { owner: string; board: string; back: () => void }) {
  const cache = useQueryClient()
  const cards = useMyCards(owner)
  const id = (boards.some((item) => item.id === board) ? board : "doing") as Board
  const title = boards.find((item) => item.id === id)!.title
  const [editing, setEditing] = useState(false)
  const [doing, setDoing] = useState<DoingBoard>({})
  const [help, setHelp] = useState<HelpWantedBoard>({})
  const [offer, setOffer] = useState<CanOfferBoard>({})
  const [visible, setVisible] = useState(true)
  const [problem, setProblem] = useState("")
  function start() {
    if (!cards.data) return
    setDoing({ ...cards.data.doing })
    setHelp({ options: [...(cards.data.help_wanted?.options ?? [])], note: cards.data.help_wanted?.note })
    setOffer(Object.fromEntries(offerLists.map(({ key }) => [key, [...(cards.data.can_offer?.[key] ?? [])]])))
    setVisible(cards.data.visibility === "PUBLIC")
    setProblem("")
    setEditing(true)
  }
  const save = useMutation({
    mutationFn: async () => {
      const data = cards.data!
      const cleanOffer = Object.fromEntries(offerLists.map(({ key }) => [key, (offer[key] ?? [])
        .filter((item) => item.text.trim() || item.url?.trim())
        .map((item) => ({ text: item.text.trim(), url: item.url?.trim() || null }))])) as CanOfferBoard
      return (await PersonaService.putMyCards({
        headers: { "If-Match": String(data.version) },
        body: {
          doing: id === "doing" ? doing : data.doing,
          help_wanted: id === "help" ? help : data.help_wanted,
          can_offer: id === "offer" ? cleanOffer : data.can_offer,
          visibility: visible ? "PUBLIC" : "PRIVATE",
        },
      })).data
    },
    onSuccess: (saved) => {
      cache.setQueryData(["persona-cards", owner], saved)
      setEditing(false)
      setProblem("")
    },
    onError: (error) => setProblem(problemDetail(error, "保存失败：请检查字数和条数，或刷新后重试。")),
  })
  function check() {
    if ((doing.project ?? "").length > 30 || (doing.role ?? "").length > 30) return "当前项目、我的角色各最多 30 字"
    if ((help.note ?? "").length > 100) return "补充说明最多 100 字"
    for (const { key, label } of offerLists) {
      const items = offer[key] ?? []
      if (items.some((item) => !item.text.trim() && item.url?.trim())) return `${label}：请先填写说明`
      if (items.some((item) => item.text.length > 200)) return `${label}：每条最多 200 字`
      if (items.some((item) => item.url?.trim() && !/^https?:\/\//i.test(item.url.trim())))
        return `${label}：链接需以 http:// 或 https:// 开头`
    }
    return ""
  }
  return <>
    <Top title={title} back={editing ? () => setEditing(false) : back} />
    <section className="ti-scroll persona-card-page">
      {cards.isLoading && <p className="empty-note">正在读取…</p>}
      {cards.isError && <p className="problem" role="status">读取失败。<button type="button" onClick={() => void cards.refetch()}>重试</button></p>}
      {cards.data && !editing && <>
        {!boardSummary(cards.data, id) && <button type="button" className="persona-empty" onClick={start}>还没有填写，去填写</button>}
        <BoardDetails cards={cards.data} board={id} />
        <p className="persona-note">三板块{cards.data.visibility === "PUBLIC" ? "对所有人可见" : "目前仅自己可见"}</p>
        <button type="button" className="primary" onClick={start}><Pencil size={16} />编辑</button>
      </>}
      {cards.data && editing && <form className="persona-card-form" onSubmit={(event) => {
        event.preventDefault()
        const message = check()
        if (message) setProblem(message)
        else void save.mutateAsync()
      }}>
        {id === "doing" && <>
          <Choices label="创业状态" options={statuses} value={doing.status ? [doing.status] : []}
            change={(next) => setDoing((value) => ({ ...value, status: next[0] ?? null }))} />
          <Counted label="当前项目" value={doing.project ?? ""} max={30} placeholder="例如：校园互助平台"
            change={(project) => setDoing((value) => ({ ...value, project }))} />
          <Choices label="项目进度" options={progresses} value={doing.progress ? [doing.progress] : []}
            change={(next) => setDoing((value) => ({ ...value, progress: next[0] ?? null }))} />
          <Counted label="我的角色" value={doing.role ?? ""} max={30} placeholder="例如：产品设计"
            change={(role) => setDoing((value) => ({ ...value, role }))} />
        </>}
        {id === "help" && <>
          <Choices label="希望获得（可多选）" options={helpOptions} value={help.options ?? []} multiple
            change={(options) => setHelp((value) => ({ ...value, options }))} />
          <Counted label="补充说明" value={help.note ?? ""} max={100} area placeholder="例如：想找一位会小程序开发的同学"
            change={(note) => setHelp((value) => ({ ...value, note }))} />
        </>}
        {id === "offer" && offerLists.map(({ key, label }) => {
          const items = offer[key] ?? []
          const put = (next: typeof items) => setOffer((value) => ({ ...value, [key]: next }))
          return <fieldset className="persona-field" key={key}>
            <legend>{label}<small>{items.length}/5</small></legend>
            {items.map((item, index) => <div className="persona-offer-item" key={index}>
              <input aria-label={`${label}说明`} value={item.text} placeholder="说明"
                onChange={(event) => put(items.map((entry, at) => at === index ? { ...entry, text: event.target.value } : entry))} />
              <input aria-label={`${label}链接`} value={item.url ?? ""} placeholder="链接（可选）" inputMode="url"
                onChange={(event) => put(items.map((entry, at) => at === index ? { ...entry, url: event.target.value } : entry))} />
              <button type="button" aria-label={`删除这条${label}`} onClick={() => put(items.filter((_, at) => at !== index))}><X size={14} /></button>
            </div>)}
            <button type="button" className="plain" disabled={items.length >= 5} onClick={() => put([...items, { text: "", url: "" }])}>
              {items.length >= 5 ? "最多 5 条" : "+ 添加一条"}</button>
          </fieldset>
        })}
        <label className="persona-visible"><input type="checkbox" checked={visible} onChange={(event) => setVisible(event.target.checked)} />
          三板块对他人可见<small>三个板块共用这个开关，关闭后仅自己可见</small></label>
        <button type="submit" className="primary" disabled={save.isPending}>{save.isPending ? "正在保存…" : "保存"}</button>
      </form>}
      {problem && <p className="problem" role="alert">{problem}</p>}
    </section>
  </>
}
