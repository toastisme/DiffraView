import { useId, useRef, useState } from 'react'

// One series per chart (no dual axes): the processing report's plots,
// drawn like xia2.html's -- statistics against resolution (x = 1/d², labelled
// in Å) or against batch. A null y breaks the line (a gap between sweeps).

export interface ReportPoint {
  x: number
  y: number | null
}

interface Band {
  start: number
  end: number
  label: string
}

interface Props {
  title: string
  points: ReportPoint[]
  // Formats an x value for the tick labels and the hover readout.
  formatX: (x: number) => string
  xLabel: string
  yDecimals?: number
  // Alternate shading behind the plot, e.g. each sweep's batch range.
  bands?: Band[]
  // Fixed y range (e.g. 0–1 for CC½, 0–100 for completeness).
  yMin?: number
  yMax?: number
  // A horizontal reference, e.g. CC½ = 0.3, xia2's resolution criterion.
  reference?: { y: number; label: string }
}

const WIDTH = 360
const HEIGHT = 190
const PAD_LEFT = 40
const PAD_RIGHT = 10
const PAD_TOP = 10
const PAD_BOTTOM = 32

function niceTicks(min: number, max: number, count = 4): number[] {
  const span = max - min
  if (!(span > 0)) return [min]
  const raw = span / count
  const magnitude = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].map(m => m * magnitude).find(s => s >= raw) ?? raw
  const ticks = []
  for (let t = Math.ceil(min / step) * step; t <= max + step * 1e-6; t += step) {
    ticks.push(Number(t.toFixed(10)))
  }
  return ticks
}

export function ReportChart({
  title,
  points,
  formatX,
  xLabel,
  yDecimals = 2,
  bands,
  yMin,
  yMax,
  reference,
}: Props) {
  const clipId = useId().replace(/:/g, '')
  const svgRef = useRef<SVGSVGElement>(null)
  const [hover, setHover] = useState<number | null>(null)

  const valid = points.filter((p): p is { x: number; y: number } => p.y !== null)
  const geometry = (() => {
    if (valid.length === 0) return null
    const xs = points.map(p => p.x)
    const minX = Math.min(...xs)
    const maxX = Math.max(...xs)
    const ys = valid.map(p => p.y).concat(reference ? [reference.y] : [])
    let lo = yMin ?? Math.min(...ys)
    let hi = yMax ?? Math.max(...ys)
    if (yMin === undefined && lo > 0 && lo < hi * 0.5) lo = 0
    if (yMax === undefined) hi += (hi - lo) * 0.06 // headroom for the top point
    if (hi - lo < 1e-9) {
      hi += Math.max(Math.abs(hi) * 0.1, 1e-3)
      lo -= yMin === undefined ? Math.max(Math.abs(lo) * 0.1, 1e-3) : 0
    }
    const plotW = WIDTH - PAD_LEFT - PAD_RIGHT
    const plotH = HEIGHT - PAD_TOP - PAD_BOTTOM
    const toX = (x: number) =>
      PAD_LEFT + (maxX > minX ? ((x - minX) / (maxX - minX)) * plotW : plotW / 2)
    const toY = (y: number) => PAD_TOP + plotH - ((y - lo) / (hi - lo)) * plotH
    return { minX, maxX, lo, hi, plotW, plotH, toX, toY }
  })()

  if (!geometry) {
    return (
      <figure className="rounded-lg border border-border bg-card p-2">
        <figcaption className="text-xs font-medium">{title}</figcaption>
        <p className="py-6 text-center text-xs text-muted-foreground">No data</p>
      </figure>
    )
  }
  const { minX, maxX, lo, hi, plotW, plotH, toX, toY } = geometry
  const plotBottom = PAD_TOP + plotH

  // Line segments, broken at nulls.
  const segments: string[] = []
  let current = ''
  for (const p of points) {
    if (p.y === null) {
      if (current) segments.push(current)
      current = ''
      continue
    }
    current += `${current ? ' L' : 'M'} ${toX(p.x).toFixed(1)} ${toY(p.y).toFixed(1)}`
  }
  if (current) segments.push(current)

  const xTicks = niceTicks(minX, maxX, 4).filter(t => t >= minX && t <= maxX)
  const yTicks = niceTicks(lo, hi, 4)
  const hovered = hover !== null ? points[hover] : null

  const onMove = (event: React.PointerEvent<SVGSVGElement>) => {
    const svg = svgRef.current
    if (!svg) return
    const rect = svg.getBoundingClientRect()
    const x = ((event.clientX - rect.left) / rect.width) * WIDTH
    let best: number | null = null
    let bestDist = Infinity
    points.forEach((p, i) => {
      if (p.y === null) return
      const d = Math.abs(toX(p.x) - x)
      if (d < bestDist) {
        bestDist = d
        best = i
      }
    })
    setHover(best)
  }

  return (
    <figure className="rounded-lg border border-border bg-card p-2">
      <figcaption className="flex items-baseline justify-between gap-2 text-xs">
        <span className="font-medium">{title}</span>
        {hovered && hovered.y !== null && (
          <span className="tabular-nums text-muted-foreground">
            <span className="font-semibold text-foreground">{hovered.y.toFixed(yDecimals)}</span>
            {' at '}
            {formatX(hovered.x)}
          </span>
        )}
      </figcaption>
      <svg
        ref={svgRef}
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        className="w-full h-auto touch-none"
        role="img"
        aria-label={title}
        onPointerMove={onMove}
        onPointerLeave={() => setHover(null)}
      >
        <defs>
          <clipPath id={`clip-${clipId}`}>
            <rect x={PAD_LEFT} y={PAD_TOP} width={plotW} height={plotH} />
          </clipPath>
        </defs>
        {bands?.map((band, i) =>
          i % 2 === 1 ? (
            <rect
              key={band.label + i}
              x={toX(band.start)}
              y={PAD_TOP}
              width={Math.max(toX(band.end) - toX(band.start), 1)}
              height={plotH}
              className="fill-muted"
              opacity={0.6}
            >
              <title>{band.label}</title>
            </rect>
          ) : null,
        )}
        {yTicks.map(t => (
          <g key={t}>
            <line
              x1={PAD_LEFT}
              x2={PAD_LEFT + plotW}
              y1={toY(t)}
              y2={toY(t)}
              className="stroke-border"
              strokeOpacity={0.6}
              strokeDasharray="2 3"
            />
            <text
              x={PAD_LEFT - 5}
              y={toY(t) + 3}
              textAnchor="end"
              fontSize={9}
              className="fill-muted-foreground"
            >
              {t}
            </text>
          </g>
        ))}
        <line x1={PAD_LEFT} x2={PAD_LEFT} y1={PAD_TOP} y2={plotBottom} className="stroke-border" />
        <line
          x1={PAD_LEFT}
          x2={PAD_LEFT + plotW}
          y1={plotBottom}
          y2={plotBottom}
          className="stroke-border"
        />
        {xTicks.map(t => (
          <text
            key={t}
            x={toX(t)}
            y={plotBottom + 12}
            textAnchor="middle"
            fontSize={9}
            className="fill-muted-foreground"
          >
            {formatX(t)}
          </text>
        ))}
        <text
          x={PAD_LEFT + plotW / 2}
          y={HEIGHT - 4}
          textAnchor="middle"
          fontSize={9}
          className="fill-muted-foreground"
        >
          {xLabel}
        </text>
        {reference && (
          <g>
            <line
              x1={PAD_LEFT}
              x2={PAD_LEFT + plotW}
              y1={toY(reference.y)}
              y2={toY(reference.y)}
              className="stroke-muted-foreground"
              strokeDasharray="5 4"
            />
            <text
              x={PAD_LEFT + 4}
              y={toY(reference.y) - 3}
              textAnchor="start"
              fontSize={9}
              className="fill-muted-foreground"
            >
              {reference.label}
            </text>
          </g>
        )}
        <g clipPath={`url(#clip-${clipId})`} className="text-[#257de0] dark:text-[#338ced]">
          {segments.map((d, i) => (
            <path
              key={i}
              d={d}
              fill="none"
              stroke="currentColor"
              strokeWidth={2}
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          ))}
          {valid.length <= 40 &&
            valid.map((p, i) => (
              <circle key={i} cx={toX(p.x)} cy={toY(p.y)} r={2.5} fill="currentColor" />
            ))}
        </g>
        {hovered && hovered.y !== null && (
          <g className="text-[#257de0] dark:text-[#338ced]" pointerEvents="none">
            <line
              x1={toX(hovered.x)}
              x2={toX(hovered.x)}
              y1={PAD_TOP}
              y2={plotBottom}
              className="stroke-muted-foreground"
              strokeOpacity={0.6}
            />
            <circle
              cx={toX(hovered.x)}
              cy={toY(hovered.y)}
              r={4.5}
              fill="currentColor"
              className="stroke-card"
              strokeWidth={2}
            />
          </g>
        )}
      </svg>
    </figure>
  )
}
