import type { CSSProperties } from "react"

// DialogContent's style: fades and zooms in, without the slide from the corner
// (inline, so it beats the dialog's slide classes)
export const DIALOG_NO_SLIDE = {
  "--tw-enter-translate-x": "0",
  "--tw-enter-translate-y": "0",
  "--tw-exit-translate-x": "0",
  "--tw-exit-translate-y": "0",
} as CSSProperties
