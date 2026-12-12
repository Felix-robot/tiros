import type { GlisseSpring } from "./glisse"
export function createSpring(
  value: number,
  stiffness: number,
  damping: number,
  paint: (v: number) => void,
): GlisseSpring
export function springing(): boolean
export function within(since: number, span: number): boolean
export function prefersReducedMotion(): boolean
