import { execSync } from "node:child_process"
import fs from "node:fs"
import path from "node:path"
import tailwindcss from "@tailwindcss/vite"
import { tanstackRouter } from "@tanstack/router-plugin/vite"
import react from "@vitejs/plugin-react-swc"
import { defineConfig, type Plugin } from "vite"

/* Production builds for the live site set TIROS_ASSET_BASE (deploy/pack-release.sh): the hashed files under
   assets/ are then also uploaded to a CDN bucket in mainland China (ops/cos_sync.py, run by the release script) and loaded from there,
   while the page, /api, boot.js, sw.js and the public/ files stay on our own server. Empty: everything from
   our own server, as before (local dev, tests). */
const ASSET_BASE = (process.env.TIROS_ASSET_BASE ?? "").replace(/\/+$/, "")

/* Preload the chunks the first screen needs, chosen by public/boot.js before the app script runs: the app for a signed-in visit to /,
   the welcome or sign-in page otherwise. Saves the round trips of discovering them one import at a time
   (the server is in Hong Kong; many visitors are on slow mobile links). */
function routePreload(): Plugin {
  return {
    name: "tiros-route-preload",
    apply: "build",
    transformIndexHtml: {
      order: "post",
      handler(page, ctx) {
        let html = page
        const bundle = ctx.bundle
        if (!bundle) return html
        const chunks = Object.values(bundle).filter((c) => c.type === "chunk")
        const entry = chunks.find((c) => c.isEntry)
        const have = new Set([entry?.fileName, ...(entry?.imports ?? [])])
        const files = (...names: (string | RegExp)[]) => {
          const roots = chunks.filter(
            (c) =>
              !c.isEntry &&
              names.some((n) =>
                typeof n === "string"
                  ? c.name === n
                  : n.test(c.facadeModuleId ?? ""),
              ),
          )
          const out = new Set<string>()
          const walk = (f: string) => {
            if (out.has(f)) return
            out.add(f)
            const c = bundle[f]
            if (c?.type === "chunk") for (const i of c.imports) walk(i)
          }
          for (const r of roots) walk(r.fileName)
          const css = new Set<string>()
          for (const f of out) {
            const c = bundle[f] as {
              viteMetadata?: { importedCss: Set<string> }
            }
            for (const x of c.viteMetadata?.importedCss ?? []) css.add(x)
          }
          return [...[...out].filter((f) => !have.has(f)), ...css].map(
            (f) => `/${f}`,
          )
        }
        const map: Record<string, unknown> = {
          app: files("App", /routes\/_layout(\/index)?\.tsx/),
          welcome: files("welcome"),
          login: files("login"),
          signup: files("signup"),
          /* the screen groups the app loads after its first screen (screens/index.ts), fetched while idle */
          groups: files(/screens\/(feed|msgs|contacts|settings)\/index\.ts$/),
        }
        /* With a CDN base the app's own tags leave the page: public/boot.js adds them with the base it picks
           (the CDN, or our own server if the CDN failed), see its comments. */
        if (ASSET_BASE && entry) {
          const css = [
            ...((entry as { viteMetadata?: { importedCss: Set<string> } })
              .viteMetadata?.importedCss ?? []),
          ]
          const own = new Set([entry.fileName, ...entry.imports, ...css])
          const before = html
          html = html.replace(
            /\s*<(script|link)\b[^>]*\b(?:src|href)="\/([^"]+)"[^>]*>(?:<\/script>)?/g,
            (tag, _t, f) => (own.has(f) ? "" : tag),
          )
          if (html === before)
            throw new Error("routePreload: entry tags not found in index.html")
          map.base = ASSET_BASE
          map.entry = {
            js: `/${entry.fileName}`,
            css: css.map((f) => `/${f}`),
            pre: entry.imports.map((f) => `/${f}`),
          }
        }
        /* read by public/boot.js (an inline script would be blocked by the page's CSP, script-src 'self') */
        return {
          html,
          tags: [
            {
              tag: "script",
              attrs: { type: "application/json", id: "tiros-preload" },
              children: JSON.stringify(map),
              injectTo: "head-prepend",
            },
          ],
        }
      },
    },
  }
}

/* Every build gets its own id (TIROS_BUILD_ID, else commit + build time): compiled into the app as __TIROS_BUILD__,
   written to /version.json (fetched no-store from our own server, never the CDN) and into sw.js, so pages left
   open across a release notice it and reload at a safe moment (src/lib/appUpdate.ts). */
const BUILD_ID = (() => {
  if (process.env.TIROS_BUILD_ID) return process.env.TIROS_BUILD_ID
  let rev = "local"
  try {
    rev = execSync("git rev-parse --short HEAD", {
      stdio: ["ignore", "pipe", "ignore"],
    })
      .toString()
      .trim()
  } catch {}
  return `${rev}-${Date.now().toString(36)}`
})()

function buildVersion(): Plugin {
  return {
    name: "tiros-build-version",
    apply: "build",
    generateBundle() {
      this.emitFile({
        type: "asset",
        fileName: "version.json",
        source: JSON.stringify({ id: BUILD_ID }),
      })
    },
  }
}

/* the service worker caches the CDN's files too: it learns the CDN origin here (public/sw.js, const CDN) */
function swAssetOrigin(): Plugin {
  let outDir = ""
  return {
    name: "tiros-sw-asset-origin",
    apply: "build",
    configResolved(c) {
      outDir = path.resolve(c.root, c.build.outDir)
    },
    closeBundle() {
      const f = path.join(outDir, "sw.js")
      const src = fs.readFileSync(f, "utf8")
      /* a new id makes the browser install the new worker (it compares sw.js byte for byte) */
      let out = src.replace(
        'const BUILD = ""',
        `const BUILD = ${JSON.stringify(BUILD_ID)}`,
      )
      if (out === src) throw new Error("sw.js: const BUILD not found")
      if (ASSET_BASE) {
        const before = out
        out = out.replace(
          'const CDN = ""',
          `const CDN = ${JSON.stringify(new URL(ASSET_BASE).origin)}`,
        )
        if (out === before) throw new Error("sw.js: const CDN not found")
      }
      fs.writeFileSync(f, out)
    },
  }
}

// https://vitejs.dev/config/
export default defineConfig(({ command }) => ({
  define: {
    __TIROS_BUILD__: JSON.stringify(command === "build" ? BUILD_ID : "dev"),
  },
  build: {
    outDir: "../backend/app/frontend",
    emptyOutDir: true,
    /* the mascot pictures and sticker/emoji files stay files: inlined, every page would carry all of them */
    assetsInlineLimit: (file) =>
      file.includes("/assets/bot/") || file.includes("/stickers/assets/")
        ? false
        : undefined,
  },
  experimental: ASSET_BASE
    ? {
        /* built files find each other relative to the file that refers to them, so a chunk loaded from the CDN
           loads its imports, CSS fonts and pictures from the CDN, and one loaded from our server (the fallback)
           from our server. public/ files and the page's own tags keep their own-server paths. */
        renderBuiltUrl: (_f, { type, hostType }) =>
          type === "public" || hostType === "html"
            ? undefined
            : { relative: true },
      }
    : {},
  resolve: {
    alias: {
      "@": path.resolve(import.meta.dirname, "./src"),
    },
  },
  plugins: [
    tanstackRouter({
      target: "react",
      autoCodeSplitting: true,
    }),
    react(),
    routePreload(),
    buildVersion(),
    swAssetOrigin(),
    tailwindcss(),
  ],
}))
