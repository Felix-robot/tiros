export const accents = {
  slate: { name: "石板蓝", color: "#3d5a73" },
  steel: { name: "钢蓝", color: "#3272e0" },
  graphite: { name: "石墨", color: "#5d626a" },
  sage: { name: "灰绿", color: "#4d6b5f" },
} as const

export type Accent = keyof typeof accents

export const accentKey = (owner: string) => `tiros.appearance.${owner}.accent`

export function readAccent(owner: string, storage: Pick<Storage, "getItem">): Accent {
  try {
    const value = storage.getItem(accentKey(owner))
    if (value && Object.prototype.hasOwnProperty.call(accents, value)) return value as Accent
  } catch { /* Private browsing may disable storage. */ }
  return "steel"
}
