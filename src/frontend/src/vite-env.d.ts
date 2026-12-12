/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_API_URL?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}

/** this build's id (vite.config.ts BUILD_ID; "dev" under the dev server) */
declare const __TIROS_BUILD__: string
