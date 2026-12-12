export interface GlisseSpring {
  paint(): void
  set(target: number, instant?: boolean, velocity?: number): void
  tune(stiffness: number, damping: number): void
  stop(): void
}
export interface GlisseApi {
  glass(el: HTMLElement, opts?: { interactive?: boolean; selection?: boolean }): () => void
  press(el: HTMLElement): () => void
  createSpring(value: number, stiffness: number, damping: number, paint: (v: number) => void): GlisseSpring
  prefersReducedMotion(): boolean
}
declare const Glisse: GlisseApi
export default Glisse
