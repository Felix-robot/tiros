import { ReactQueryDevtools } from "@tanstack/react-query-devtools"
import {
  createRootRoute,
  HeadContent,
  Outlet,
  useLocation,
} from "@tanstack/react-router"
import { TanStackRouterDevtools } from "@tanstack/react-router-devtools"
import { lazy, Suspense } from "react"

/* loaded only when needed: they bring the admin UI kit (buttons, icons) every page would otherwise download */
const ErrorComponent = lazy(() => import("@/components/Common/ErrorComponent"))
const NotFound = lazy(() => import("@/components/Common/NotFound"))
/* 隐私同意框 (first open / new terms version); its own small chunk */
const ConsentGate = lazy(() => import("@/tiros/compliance/ConsentGate"))

export const Route = createRootRoute({
  component: Root,
  notFoundComponent: () => (
    <Suspense fallback={null}>
      <NotFound />
    </Suspense>
  ),
  errorComponent: () => (
    <Suspense fallback={null}>
      <ErrorComponent />
    </Suspense>
  ),
})

function Root() {
  const mobile = useLocation({
    select: (location) =>
      location.pathname === "/" || location.pathname.startsWith("/pa/"),
  })
  return (
    <>
      <HeadContent />
      <Outlet />
      <Suspense fallback={null}>
        <ConsentGate />
      </Suspense>
      {!mobile && (
        <>
          <TanStackRouterDevtools position="bottom-right" />
          <ReactQueryDevtools initialIsOpen={false} />
        </>
      )}
    </>
  )
}
