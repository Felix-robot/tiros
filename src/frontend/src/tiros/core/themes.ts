/* Accent themes from the Tiros V9 prototype (OKLCH-tuned, light and dark). */
export interface ThemeTone {
  acc: string
  text: string
  soft: string
  tint: string
  line: string
  on: string
  press: string
}
export interface Theme {
  name: string
  preview: string
  okl?: string
  light: ThemeTone
  dark: ThemeTone
}

export const THEMES: Record<string, Theme> = {
  ink: {
    name: "墨",
    preview: "#17181B",
    light: {
      acc: "#17181B",
      text: "#17181B",
      soft: "rgba(23,24,27,.07)",
      tint: "#F1F1EF",
      line: "rgba(23,24,27,.2)",
      on: "#FFFFFF",
      press: "#000000",
    },
    dark: {
      acc: "#F2F2F0",
      text: "#F2F2F0",
      soft: "rgba(242,242,240,.12)",
      tint: "#1C1C1E",
      line: "rgba(242,242,240,.26)",
      on: "#0E0E10",
      press: "#D8D8D5",
    },
  },
  ultra: {
    name: "群青",
    preview: "#4269D3",
    okl: "oklch(0.55 0.17 266)",
    light: {
      acc: "#4269D3",
      text: "#3559C3",
      soft: "rgba(66,105,211,0.1)",
      tint: "#EEF3FF",
      line: "rgba(66,105,211,0.26)",
      on: "#FFFFFF",
      press: "#3256BF",
    },
    dark: {
      acc: "#91B2FF",
      text: "#A4C0FF",
      soft: "rgba(145,178,255,0.16)",
      tint: "#151C2F",
      line: "rgba(145,178,255,0.32)",
      on: "#0E0E10",
      press: "#7B9CEB",
    },
  },
  indigo: {
    name: "靛蓝",
    preview: "#6B5DCF",
    okl: "oklch(0.55 0.17 285)",
    light: {
      acc: "#6B5DCF",
      text: "#5D4DBE",
      soft: "rgba(107,93,207,0.1)",
      tint: "#F2F2FE",
      line: "rgba(107,93,207,0.26)",
      on: "#FFFFFF",
      press: "#5B4ABB",
    },
    dark: {
      acc: "#ACA9FE",
      text: "#BAB8FE",
      soft: "rgba(172,169,254,0.16)",
      tint: "#1B1A2E",
      line: "rgba(172,169,254,0.32)",
      on: "#0E0E10",
      press: "#9793E7",
    },
  },
  amethyst: {
    name: "紫晶",
    preview: "#9050B4",
    okl: "oklch(0.55 0.16 312)",
    light: {
      acc: "#9050B4",
      text: "#8141A4",
      soft: "rgba(144,80,180,0.1)",
      tint: "#F9EFFF",
      line: "rgba(144,80,180,0.26)",
      on: "#FFFFFF",
      press: "#7E3EA0",
    },
    dark: {
      acc: "#CD9FEA",
      text: "#D6AFEE",
      soft: "rgba(205,159,234,0.16)",
      tint: "#221829",
      line: "rgba(205,159,234,0.32)",
      on: "#0E0E10",
      press: "#B689D2",
    },
  },
  carmine: {
    name: "胭脂",
    preview: "#BE395E",
    okl: "oklch(0.55 0.17 8)",
    light: {
      acc: "#BE395E",
      text: "#AD2751",
      soft: "rgba(190,57,94,0.1)",
      tint: "#FEEFF1",
      line: "rgba(190,57,94,0.26)",
      on: "#FFFFFF",
      press: "#A9244E",
    },
    dark: {
      acc: "#F692A5",
      text: "#FAA5B4",
      soft: "rgba(246,146,165,0.16)",
      tint: "#2C1519",
      line: "rgba(246,146,165,0.32)",
      on: "#0E0E10",
      press: "#DE7C90",
    },
  },
  cinnabar: {
    name: "朱砂",
    preview: "#C4422C",
    okl: "oklch(0.56 0.17 32)",
    light: {
      acc: "#C4422C",
      text: "#AF2D18",
      soft: "rgba(196,66,44,0.1)",
      tint: "#FEF0ED",
      line: "rgba(196,66,44,0.26)",
      on: "#FFFFFF",
      press: "#AF2D18",
    },
    dark: {
      acc: "#F89682",
      text: "#FCA897",
      soft: "rgba(248,150,130,0.16)",
      tint: "#2C1612",
      line: "rgba(248,150,130,0.32)",
      on: "#0E0E10",
      press: "#E0806D",
    },
  },
  ochre: {
    name: "赭石",
    preview: "#C17501",
    okl: "oklch(0.63 0.14 66)",
    light: {
      acc: "#C17501",
      text: "#8D5403",
      soft: "rgba(193,117,1,0.1)",
      tint: "#FDF1E6",
      line: "rgba(193,117,1,0.26)",
      on: "#141414",
      press: "#A86603",
    },
    dark: {
      acc: "#E0A76D",
      text: "#E7B687",
      soft: "rgba(224,167,109,0.16)",
      tint: "#271A0D",
      line: "rgba(224,167,109,0.32)",
      on: "#0E0E10",
      press: "#C99157",
    },
  },
  moss: {
    name: "苔绿",
    preview: "#699630",
    okl: "oklch(0.62 0.14 130)",
    light: {
      acc: "#699630",
      text: "#497101",
      soft: "rgba(105,150,48,0.1)",
      tint: "#EFF6E9",
      line: "rgba(105,150,48,0.26)",
      on: "#141414",
      press: "#588418",
    },
    dark: {
      acc: "#9FC17C",
      text: "#AFCC93",
      soft: "rgba(159,193,124,0.16)",
      tint: "#182010",
      line: "rgba(159,193,124,0.32)",
      on: "#0E0E10",
      press: "#8AAB67",
    },
  },
  malachite: {
    name: "孔雀石",
    preview: "#098158",
    okl: "oklch(0.535 0.115 162)",
    light: {
      acc: "#098158",
      text: "#027650",
      soft: "rgba(9,129,88,0.1)",
      tint: "#EBF7F0",
      line: "rgba(9,129,88,0.26)",
      on: "#FFFFFF",
      press: "#046E4A",
    },
    dark: {
      acc: "#83C5A4",
      text: "#99CFB3",
      soft: "rgba(131,197,164,0.16)",
      tint: "#122119",
      line: "rgba(131,197,164,0.32)",
      on: "#0E0E10",
      press: "#6DAF8F",
    },
  },
  verdigris: {
    name: "铜绿",
    preview: "#067D7E",
    okl: "oklch(0.535 0.09 196)",
    light: {
      acc: "#067D7E",
      text: "#057273",
      soft: "rgba(6,125,126,0.1)",
      tint: "#EAF6F6",
      line: "rgba(6,125,126,0.26)",
      on: "#FFFFFF",
      press: "#046A6B",
    },
    dark: {
      acc: "#82C2C2",
      text: "#98CCCC",
      soft: "rgba(130,194,194,0.16)",
      tint: "#112020",
      line: "rgba(130,194,194,0.32)",
      on: "#0E0E10",
      press: "#6CABAC",
    },
  },
}
