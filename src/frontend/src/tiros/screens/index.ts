/* Every screen registers itself through its group. The assistant (the first tab) is part of the app chunk; the
   other groups load after the first screen is up (core/nav.tsx waits for them if a page is opened sooner). */
import "./tiros"
import { setLazyScreens } from "../core/nav"

setLazyScreens(() =>
  Promise.all([
    import("./feed"),
    import("./msgs"),
    import("./contacts"),
    import("./settings"),
  ]),
)
