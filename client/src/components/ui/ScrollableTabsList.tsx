import * as React from "react"
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome"
import { faChevronLeft, faChevronRight } from "@fortawesome/free-solid-svg-icons"
import { TabsList } from "@/components/ui/tabs"
import { cn } from "@/lib/utils"

// A TabsList that scrolls sideways, with arrows, when its tabs don't fit
export function ScrollableTabsList({
  className,
  children,
  ...props
}: React.ComponentPropsWithoutRef<typeof TabsList>) {
  const listRef = React.useRef<HTMLDivElement>(null)
  const [canLeft, setCanLeft] = React.useState(false)
  const [canRight, setCanRight] = React.useState(false)

  const update = React.useCallback(() => {
    const el = listRef.current
    if (!el) return
    setCanLeft(el.scrollLeft > 1)
    setCanRight(el.scrollLeft + el.clientWidth < el.scrollWidth - 1)
  }, [])

  const showActive = React.useCallback(() => {
    const el = listRef.current
    const active = el?.querySelector<HTMLElement>('[role="tab"][data-state="active"]')
    if (!el || !active) return
    const left = active.offsetLeft - el.offsetLeft
    const right = left + active.offsetWidth
    if (left < el.scrollLeft) el.scrollTo({ left, behavior: "smooth" })
    else if (right > el.scrollLeft + el.clientWidth)
      el.scrollTo({ left: right - el.clientWidth, behavior: "smooth" })
  }, [])

  React.useEffect(() => {
    const el = listRef.current
    if (!el) return
    const resize = new ResizeObserver(update)
    const observeTabs = () => {
      resize.disconnect()
      resize.observe(el)
      Array.from(el.children).forEach((c) => resize.observe(c))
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
      resize.disconnect()
      mutations.disconnect()
    }
  }, [update, showActive])

  const scrollBy = (direction: number) => {
    const el = listRef.current
    if (el) el.scrollBy({ left: direction * el.clientWidth * 0.8, behavior: "smooth" })
  }

  const arrow = (direction: number, visible: boolean) =>
    visible && (
      <button
        type="button"
        tabIndex={-1}
        aria-label={direction < 0 ? "Previous tabs" : "Next tabs"}
        data-testid={direction < 0 ? "tabs-scroll-left" : "tabs-scroll-right"}
        className="shrink-0 h-full px-2 text-muted-foreground hover:text-foreground"
        onClick={() => scrollBy(direction)}
      >
        <FontAwesomeIcon icon={direction < 0 ? faChevronLeft : faChevronRight} className="h-3" />
      </button>
    )

  return (
    <div className="flex items-center w-full h-10 rounded-md bg-muted">
      {arrow(-1, canLeft)}
      <TabsList
        ref={listRef}
        onScroll={update}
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
