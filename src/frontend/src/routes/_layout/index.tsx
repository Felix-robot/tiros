import { createFileRoute } from "@tanstack/react-router"
import { TirosApp } from "@/tiros/App"

export const Route = createFileRoute("/_layout/")({
  component: TirosApp,
  head: () => ({ meta: [{ title: "Tiros" }] }),
})
