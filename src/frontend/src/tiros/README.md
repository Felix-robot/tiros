# Tiros app (V9 port)

The signed-in app at `/` and the sign-in pages are a React port of the V9 prototype
(`frontend/prototypes/Tiros_V9.html`), wired to the real backend. The look is V9's own: its stylesheet
(`styles/tiros.css`), its glass material (`vendor/glisse.js`), its icons, spring timings and markup class names.
Tailwind and shadcn are not used here (they stay with the admin pages under `components/AdminShell.tsx`).

## Layout

```
tiros/
  App.tsx            shell: phone surface, screen stack, tab bar, overlays, toasts; TirosSurface for public pages
  core/              shared building blocks — do not change without telling the owner of core (main window)
    nav.tsx          screen stack: defineScreens, useNav (push/pop/jump/replace/switchTab), useRoute
    layers.tsx       overlays: openSheet/Sheet, openAlert, confirmDialog, openPrompt, openActions, openPicker,
                     openMenu (grows from its trigger), openBeside, openContext, Modal, toast
    kit.tsx          Hdr, NavBar, RootHdr, Circle, TitlePill, PillBtn, NRow, TRow, Sw, Seg, TagChip,
                     SearchField, Badge, IconBadge, Av, Blank, Loading, ErrorBlank, errorText, Field, Composer
    icons.tsx        <Ico n="..."/> — V9's icon set (names in ICONS)
    bot.tsx          the agent's look: AgentBot, AgentAv, Orb, beginAgentTask, BOT_* option lists
    motion.ts        SPRING tiers, spring(), anim(), reduce(), phoneRect()
    drawer.tsx       account drawer (menu button / left-edge swipe)
    tabbar.tsx       the four tabs
    util.ts          fmtTime, fmtAgo, dayLabel, fmtDate, initialOf, azGroups, colorFor, clientId, …
    prefs.ts         device-local display settings (theme, accent, motion, text size)
  api/               shared data access: base.ts (authFetch, uploadMedia, useMediaUrl, readEvents SSE),
                     me.ts (useMe, useAccount, useMyProfile, useFollowSummary)
  auth/              sign-in, sign-up, password pages; legal.tsx (用户协议、隐私政策)
  screens/<group>/   screens, one folder per group; each folder's index.ts registers its routes
  styles/            fonts.css, glisse-base.css, tiros.css (V9, insets adapted), app.css (additions)
                     tiros.css and glisse-base.css stay close to V9 and are excluded from biome; the one
                     local change is that fixed top paddings became calc(var(--ti) + N), since the app has
                     no fake status bar. Put new rules in app.css or the screen folder's own css.
```

## Writing a screen

A screen is a component registered under a route name (the V9 `SCREENS.<name>`):

```tsx
// screens/feed/index.ts
defineScreens({ post: { C: PostScreen, cls: () => "post-scr" } })

// screens/feed/PostScreen.tsx
export function PostScreen({ r }: { r: Route }) {   // r.id = the post id
  const nav = useNav()
  const q = useQuery({ queryKey: ["tiros", "post", r.id], queryFn: … })
  return (
    <>
      <NavBar t="帖子" right={<Circle icon="more" label="更多" onClick={(el) => openMenu(el, items)} />} />
      <div className="scroll post-scroll">…</div>
      <div className="dock"><Composer placeholder="写评论" onSend={…} /></div>
    </>
  )
}
```

- The returned elements go inside `<section class="screen …">`; use the same structure and class names as the
  V9 renderer for that screen (`hdr` → `.scroll` → `.dock`), so tiros.css styles it unchanged.
- Navigation: `nav.push({ n: "person", id: handle })`, `nav.pop()`, `nav.push(r, { up: true })` for pages that
  rise from the bottom (compose), `{ fade: true }` for search. Route params go in `id` or `p` (serialisable).
- Root pages (`tiros`, `feed`, `msgs`, `contacts`) use `RootHdr`; pushed pages use `NavBar`.
- Overlays: always the functions in `core/layers.tsx`, never your own fixed-position divs.
- React escapes text. Never use `dangerouslySetInnerHTML` with user or server content.
- States: every list has loading (`<Loading/>`), empty (`<Blank title=…>…</Blank>`, V9 wording) and error
  (`<ErrorBlank error={q.error} retry={q.refetch}/>`). Mutations show `toast(...)` on success only when it
  really happened, and `toast(errorText(e))` on failure.

## Data

- Generated SDK: `import { ContentService, … } from "@/client"` (types in `@/client`). It throws on HTTP
  errors (axios). Pass `throwOnError: true` anyway for clear types. Read `frontend/openapi.json` for exact
  request bodies.
- Writes that need `If-Match`: `headers: ifMatch(version)` from `api/base.ts`. Creates that need an
  `Idempotency-Key`: `headers: { "Idempotency-Key": clientId() }`.
- Query keys start with `"tiros"`: `["tiros", "<thing>", id]`. The shell refetches active `["tiros"]` queries when
  the app returns to the foreground.
- Media is served only with the bearer token: `useMediaUrl(mediaId)` gives an object URL; upload with
  `uploadMedia(file, purpose)`.
- Live updates: rooms have SSE (`readEvents("/rooms/{id}/events", …)`); direct messages poll.
- Reference for API usage: the previous React app in `src/components/mobile/` (V6) already calls most endpoints.
- Product rules: `docs/Tiros_V9-前端对接说明.md` (§2 the screen ↔ endpoint table, §3 data model, §4 what the
  backend lacks, §5 where the four new features go, §6 conflicts and their decisions). Hidden in this release:
  join approval, invite policy, long invite links, add-contact, group files, calls, 同校 filters.

## V9 reference

- Source split into pieces at `~/work/tiros/v9src/` (`app.js`, `tiros.css`). Find a screen with
  `grep -n "SCREENS.<name>=" app.js`; helpers it calls are defined nearby (search the name).
- Screenshots of every V9 screen: `~/work/tiros/shots/v9/<name>.png` (402×874 @2x).

## Running

- Dev server (SQLite, fake model and search): `~/work/tiros/dev/server.sh` serves the built app on
  http://127.0.0.1:8000 (already running for local work; do not reset its database). Rebuild the frontend with
  `~/work/tiros/dev/heavy.sh npx vite build` from `frontend/` and reload the page.
- Seed data: `~/work/tiros/dev/seed.py` (ids in `seed.json`); accounts `lin|mia|chen|zhou|ning|alex@example.com`,
  password `password123`.
- Type check: `~/work/tiros/dev/heavy.sh npx tsc -p tsconfig.build.json --noEmit` (from `frontend/`).
  Heavy commands (tsc, vite build, playwright, pytest) always go through `heavy.sh`, one at a time.
