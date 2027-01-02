import { useEffect, useRef } from "react"
import { cn } from "@/lib/utils"
import { KIND_LABELS, kindColor } from "./nodeStyle"

export interface PickerEntry {
  key: string
  kind: string
  label: string
  // Why it can't be added, if it can't
  disabled?: string
}

interface Props {
  x: number
  y: number
  label: string
  entries: PickerEntry[]
  emptyText?: string
  onSelect: (key: string) => void
  onClose: () => void
}

export function NodePicker({ x, y, label, entries, emptyText = "No nodes can follow this one", onSelect, onClose }: Props) {
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const onMouseDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose()
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose()
    }
    window.addEventListener("mousedown", onMouseDown)
    window.addEventListener("keydown", onKey)
    return () => {
      window.removeEventListener("mousedown", onMouseDown)
      window.removeEventListener("keydown", onKey)
    }
  }, [onClose])

  const kinds = [...new Set(entries.map((e) => e.kind))]

  return (
    <div
      ref={ref}
      className="absolute z-50 min-w-52 max-h-[70%] overflow-y-auto rounded-md border border-border bg-card shadow-xl"
      style={{ left: x, top: y }}
      onMouseDown={(e) => e.stopPropagation()}
      data-testid="node-picker"
    >
      <div className="px-3 py-2 border-b border-border">
        <p className="text-xs font-semibold text-muted-foreground">{label}</p>
      </div>
      {entries.length === 0 ? (
        <p className="px-3 py-3 text-xs text-muted-foreground">{emptyText}</p>
      ) : (
        <div className="p-1">
          {kinds.map((kind, i) => (
            <div key={kind}>
              {i > 0 && <div className="my-1 h-px bg-border mx-1" />}
              <div className="px-2 py-1 text-xs font-semibold" style={{ color: kindColor(kind) }}>
                {KIND_LABELS[kind] ?? kind}
              </div>
              {entries
                .filter((e) => e.kind === kind)
                .map((entry) => (
                  <button
                    key={entry.key}
                    disabled={!!entry.disabled}
                    title={entry.disabled}
                    className={cn(
                      "flex w-full items-center gap-2.5 rounded-sm px-2 py-1.5 text-sm text-left transition-colors",
                      entry.disabled ? "text-muted-foreground/50 cursor-not-allowed" : "text-foreground hover:bg-muted"
                    )}
                    onClick={() => !entry.disabled && onSelect(entry.key)}
                  >
                    <span
                      className="size-2 rounded-full flex-shrink-0"
                      style={{ backgroundColor: entry.disabled ? undefined : kindColor(kind) }}
                    />
                    {entry.label}
                  </button>
                ))}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
