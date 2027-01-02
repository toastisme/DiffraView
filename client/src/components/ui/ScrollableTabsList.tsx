import * as React from "react"
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome"
import { faChevronLeft, faChevronRight } from "@fortawesome/free-solid-svg-icons"
import { TabsList } from "@/components/ui/tabs"
import { cn } from "@/lib/utils"

// The edges tabs are shown within (inside the list's padding)
function edges(el: HTMLElement) {
  const rect = el.getBoundingClientRect()
  const style = getComputedStyle(el)
  return {
    left: rect.left + parseFloat(style.paddingLeft),
    right: rect.right - parseFloat(style.paddingRight),
  }
}

// Scrolls just enough to show tab whole, flush with the nearer edge
function reveal(el: HTMLElement, tab: Element) {
  const { left, right } = edges(el)
  const rect = tab.getBoundingClientRect()
  if (rect.left < left) el.scrollTo({ left: el.scrollLeft - (left - rect.left), behavior: "smooth" })
  else if (rect.right > right) el.scrollTo({ left: el.scrollLeft + (rect.right - right), behavior: "smooth" })
}

// Tabs may sit in display: contents wrappers (StepTabMenu)
const tabsIn = (el: HTMLElement) => Array.from(el.querySelectorAll<HTMLElement>('[role="tab"]'))

// A TabsList that scrolls sideways, with arrows, when its tabs don't fit.
// fillCount: the first tabs and the gaps between them are filled with fillColor.
export function ScrollableTabsList({
  className,
  children,
  fillCount = 0,
  fillColor,
  style,
  ...props
}: React.ComponentPropsWithoutRef<typeof TabsList> & { fillCount?: number; fillColor?: string }) {
  const outerRef = React.useRef<HTMLDivElement>(null)
  const listRef = React.useRef<HTMLDivElement>(null)
  const [overflow, setOverflow] = React.useState(false)
  const [canLeft, setCanLeft] = React.useState(false)
  const [canRight, setCanRight] = React.useState(false)
  const [fill, setFill] = React.useState<{ left: number; top: number; width: number; height: number } | null>(null)
  const fillCountRef = React.useRef(fillCount)
  fillCountRef.current = fillCount

  const update = React.useCallback(() => {
    const el = listRef.current
    const outer = outerRef.current
    // Hidden (display: none) measures 0; keep what it was
    if (!el || !outer || outer.clientWidth === 0) return
    // Against the whole bar, so showing the arrows doesn't keep them shown
    setOverflow(el.scrollWidth > outer.clientWidth + 1)
    setCanLeft(el.scrollLeft > 1)
    setCanRight(el.scrollLeft + el.clientWidth < el.scrollWidth - 1)
    const tabs = tabsIn(el)
    const count = Math.min(fillCountRef.current, tabs.length)
    if (count === 0) {
      setFill(null)
      return
    }
    const list = el.getBoundingClientRect()
    const first = tabs[0].getBoundingClientRect()
    const last = tabs[count - 1].getBoundingClientRect()
    const next = {
      left: first.left - list.left + el.scrollLeft,
      top: first.top - list.top,
      width: last.right - first.left,
      height: first.height,
    }
    setFill((prev) => prev && Object.entries(next).every(([k, v]) => prev[k as keyof typeof next] === v) ? prev : next)
  }, [])

  const showActive = React.useCallback(() => {
    const el = listRef.current
    const active = el?.querySelector<HTMLElement>('[role="tab"][data-state="active"]')
    if (el && active && el.clientWidth > 0) reveal(el, active)
  }, [])

  React.useEffect(() => {
    const el = listRef.current
    if (!el) return
    // Again after resizing (shown arrows narrow the list); next frame, as the
    // arrows resize it again (else "ResizeObserver loop" errors)
    let frame = 0
    const resize = new ResizeObserver(() => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => {
        update()
        showActive()
      })
    })
    const observeTabs = () => {
      resize.disconnect()
      resize.observe(el)
      if (outerRef.current) resize.observe(outerRef.current)
      tabsIn(el).forEach((c) => resize.observe(c))
    }
    observeTabs()
    const mutations = new MutationObserver((records) => {
      if (records.some((r) => r.type === "childList")) observeTabs()
      if (records.some((r) => r.attributeName === "data-state")) showActive()
      update()
    })
    mutations.observe(el, { childList: true, subtree: true, attributes: true, attributeFilter: ["data-state"] })
    update()
    showActive()
    return () => {
      cancelAnimationFrame(frame)
      resize.disconnect()
      mutations.disconnect()
    }
  }, [update, showActive])

  React.useEffect(update, [fillCount, update])

  // The next tab not wholly shown, in that direction, is brought in whole
  const step = (direction: number) => {
    const el = listRef.current
    if (!el) return
    const { left, right } = edges(el)
    const tabs = tabsIn(el)
    const next = direction > 0
      ? tabs.find((t) => t.getBoundingClientRect().right > right + 1)
      : [...tabs].reverse().find((t) => t.getBoundingClientRect().left < left - 1)
    if (next) reveal(el, next)
  }

  const arrow = (direction: number, enabled: boolean) =>
    overflow && (
      <button
        type="button"
        tabIndex={-1}
        aria-label={direction < 0 ? "Previous tabs" : "Next tabs"}
        data-testid={direction < 0 ? "tabs-scroll-left" : "tabs-scroll-right"}
        className="shrink-0 h-full px-2 text-muted-foreground hover:text-foreground disabled:opacity-30 disabled:hover:text-muted-foreground"
        disabled={!enabled}
        onClick={() => step(direction)}
      >
        <FontAwesomeIcon icon={direction < 0 ? faChevronLeft : faChevronRight} className="h-3" />
      </button>
    )

  return (
    <div ref={outerRef} className="flex items-center w-full h-10 rounded-md bg-muted">
      {arrow(-1, canLeft)}
      <TabsList
        ref={listRef}
        onScroll={update}
        style={fill && fillColor ? {
          ...style,
          // Scrolls with the tabs
          backgroundImage: `linear-gradient(${fillColor}, ${fillColor})`,
          backgroundRepeat: "no-repeat",
          backgroundAttachment: "local",
          backgroundPosition: `${fill.left}px ${fill.top}px`,
          backgroundSize: `${fill.width}px ${fill.height}px`,
        } : style}
        className={cn(
          className,
          "flex-1 min-w-0 justify-start overflow-x-auto overflow-y-hidden [scrollbar-width:none] [&::-webkit-scrollbar]:hidden",
          "[&>*]:shrink-0 [&>*:first-child]:ml-auto [&>*:last-child]:mr-auto",
        )}
        {...props}
      >
        {children}
      </TabsList>
      {arrow(1, canRight)}
    </div>
  )
}
