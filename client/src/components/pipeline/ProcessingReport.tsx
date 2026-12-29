import { useState } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'
import type {
  MergingBin, ProcessingReportData as ProcessingReport, ReportSweep, SweepClusters, Table1Merging,
} from './reportTypes'
import { ReportChart, type ReportPoint } from './ReportChart'

// The xia2-style report under the Pipeline Output table, one per scaled unit
// (pipeline/processing_report.py): xia2.txt's Table 1, symmetry and cell,
// xia2.html's plots by resolution and by batch, the resolution-shell table
// and xia2.txt's per-sweep processing lines.

// xia2's Table 1 rows (processing_report.TABLE1_ROWS).
const TABLE1: { key: keyof MergingBin; label: string; decimals: number }[] = [
  { key: 'dMin', label: 'High resolution limit', decimals: 2 },
  { key: 'dMax', label: 'Low resolution limit', decimals: 2 },
  { key: 'completeness', label: 'Completeness', decimals: 1 },
  { key: 'multiplicity', label: 'Multiplicity', decimals: 1 },
  { key: 'iOverSigma', label: 'I/sigma', decimals: 1 },
  { key: 'rMerge', label: 'Rmerge(I)', decimals: 3 },
  { key: 'rMeas', label: 'Rmeas(I)', decimals: 3 },
  { key: 'rPim', label: 'Rpim(I)', decimals: 3 },
  { key: 'ccHalf', label: 'CC half', decimals: 3 },
  { key: 'nObs', label: 'Total observations', decimals: 0 },
  { key: 'nUniq', label: 'Total unique', decimals: 0 },
]

// xia2's extra rows for anomalous data (processing_report.TABLE1_ANOM_ROWS).
const TABLE1_ANOM: { key: keyof MergingBin; label: string; decimals: number }[] = [
  { key: 'anomCompleteness', label: 'Anomalous completeness', decimals: 1 },
  { key: 'anomMultiplicity', label: 'Anomalous multiplicity', decimals: 1 },
  { key: 'ccAnom', label: 'Anomalous correlation', decimals: 3 },
  { key: 'anomSlope', label: 'Anomalous slope', decimals: 3 },
]

const SHELL_COLUMNS: { key: keyof MergingBin; header: string; decimals: number }[] = [
  { key: 'dMax', header: 'd max', decimals: 2 },
  { key: 'dMin', header: 'd min', decimals: 2 },
  { key: 'nObs', header: '#obs', decimals: 0 },
  { key: 'nUniq', header: '#uniq', decimals: 0 },
  { key: 'multiplicity', header: 'mult.', decimals: 2 },
  { key: 'completeness', header: '% comp', decimals: 1 },
  { key: 'iOverSigma', header: '<I/σI>', decimals: 1 },
  { key: 'rMerge', header: 'Rmerge', decimals: 3 },
  { key: 'rMeas', header: 'Rmeas', decimals: 3 },
  { key: 'rPim', header: 'Rpim', decimals: 3 },
  { key: 'ccHalf', header: 'CC½', decimals: 3 },
]

const STATUS_LEGEND: [string, string][] = [
  ['o', 'good'],
  ['%', 'ok'],
  ['!', 'bad rmsd'],
  ['O', 'overloaded'],
  ['#', 'many bad'],
  ['.', 'weak'],
  ['@', 'abandoned'],
]

const STATUS_CLASS: Record<string, string> = {
  o: 'text-emerald-700 dark:text-emerald-400',
  '%': 'text-amber-700 dark:text-amber-400',
  '!': 'text-red-700 dark:text-red-400',
  O: 'text-amber-700 dark:text-amber-400',
  '#': 'text-red-700 dark:text-red-400',
  '.': 'text-muted-foreground',
  '@': 'text-red-700 dark:text-red-400',
}

function fmt(value: number | null | undefined, decimals: number): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  return decimals === 0 ? String(Math.round(value)) : value.toFixed(decimals)
}

// xia2's "11.379(10)": the error in units of the last digit shown.
function withSd(value: number, sd: number | null | undefined): string {
  // Fixed by symmetry (90°) or unknown.
  if (!sd || sd < 1e-6) return value.toFixed(Number.isInteger(value) ? 1 : 3)
  const decimals = Math.min(6, Math.max(0, 1 - Math.floor(Math.log10(sd))))
  return `${value.toFixed(decimals)}(${Math.round(sd * 10 ** decimals)})`
}

const dLabel = (x: number) => (x > 0 ? `${(1 / Math.sqrt(x)).toFixed(2)} Å` : '∞')

function Section({
  title,
  children,
  defaultOpen = true,
}: {
  title: string
  children: React.ReactNode
  defaultOpen?: boolean
}) {
  const [open, setOpen] = useState(defaultOpen)
  return (
    <section className="space-y-2">
      <button
        type="button"
        className="flex items-center gap-1 text-xs font-semibold text-foreground"
        onClick={() => setOpen(o => !o)}
      >
        {open ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />}
        {title}
      </button>
      {open && <div className="pl-4 space-y-2">{children}</div>}
    </section>
  )
}

function Table1({ heading, merging }: { heading: string; merging?: Table1Merging }) {
  if (!merging) return null
  const rows = merging.anomalous ? [...TABLE1, ...TABLE1_ANOM] : TABLE1
  return (
    <table className="text-xs tabular-nums border-collapse">
      <thead>
        <tr className="border-b border-border">
          <th className="px-2 py-1 text-left font-medium">{heading}</th>
          <th className="px-2 py-1 text-right font-medium">Overall</th>
          <th className="px-2 py-1 text-right font-medium">Low</th>
          <th className="px-2 py-1 text-right font-medium">High</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(row => (
          <tr key={row.key} className="even:bg-muted/40">
            <td className="px-2 py-0.5 whitespace-nowrap">{row.label}</td>
            {(['overall', 'low', 'high'] as const).map(col => (
              <td key={col} className="px-2 py-0.5 text-right">
                {fmt(merging[col][row.key] as number | null, row.decimals)}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function Symmetry({ report }: { report: ProcessingReport }) {
  const cell = report.unitCell
  if (!report.spaceGroup && !cell) return null
  return (
    <div className="text-xs space-y-1">
      {report.spaceGroup && (
        <p>
          Assuming spacegroup: <span className="font-medium">{report.spaceGroup}</span>
        </p>
      )}
      {cell && (
        <div>
          <p>
            Unit cell (with estimated std devs){' '}
            <span className="text-muted-foreground">— {cell.basis}</span>:
          </p>
          <p className="font-mono">
            {cell.values.slice(0, 3).map((v, i) => withSd(v, cell.sds?.[i])).join('  ')}
          </p>
          <p className="font-mono">
            {cell.values.slice(3).map((v, i) => withSd(v, cell.sds?.[i + 3])).join('  ')}
          </p>
        </div>
      )}
    </div>
  )
}

function resolutionPoints(shells: MergingBin[], key: keyof MergingBin): ReportPoint[] {
  return shells
    .filter(s => s.dMin && s.dMax)
    .map(s => ({
      x: (1 / (s.dMin as number) ** 2 + 1 / (s.dMax as number) ** 2) / 2,
      y: (s[key] as number | null) ?? null,
    }))
}

function ResolutionPlots({ shells }: { shells: MergingBin[] }) {
  return (
    <div className="grid grid-cols-1 md:grid-cols-2 gap-2 max-w-4xl">
      <ReportChart
        title="CC½ vs resolution"
        points={resolutionPoints(shells, 'ccHalf')}
        formatX={dLabel}
        xLabel="Resolution (Å)"
        yDecimals={3}
        yMin={0}
        yMax={1}
        reference={{ y: 0.3, label: 'CC½ = 0.3' }}
      />
      <ReportChart
        title="<I/σ(I)> vs resolution"
        points={resolutionPoints(shells, 'iOverSigma')}
        formatX={dLabel}
        xLabel="Resolution (Å)"
        yDecimals={1}
      />
      <ReportChart
        title="Completeness vs resolution (%)"
        points={resolutionPoints(shells, 'completeness')}
        formatX={dLabel}
        xLabel="Resolution (Å)"
        yDecimals={1}
        yMin={0}
        yMax={100}
      />
      <ReportChart
        title="Multiplicity vs resolution"
        points={resolutionPoints(shells, 'multiplicity')}
        formatX={dLabel}
        xLabel="Resolution (Å)"
        yDecimals={2}
      />
    </div>
  )
}

function BatchPlots({ batches }: { batches: NonNullable<ProcessingReport['batches']> }) {
  // Sweeps' batch numbers are offset by xia2's convention (1-25, 101-125,
  // ...), so plotting raw batches leaves each sweep a sliver between empty
  // gaps. Plot against position instead -- each sweep's batches end to end,
  // a one-step gap (and a break in the line) between sweeps -- and label
  // ticks and the readout with the real batch number.
  const positions: number[] = []
  const toBatch = new Map<number, number>()
  let pos = 0
  batches.batch.forEach((b, i) => {
    if (i > 0) pos += b - batches.batch[i - 1] > 1 ? 2 : 1
    positions.push(pos)
    toBatch.set(pos, b)
  })
  const series = (values: (number | null)[] | null): ReportPoint[] => {
    if (!values) return []
    const points: ReportPoint[] = []
    positions.forEach((x, i) => {
      if (i > 0 && x - positions[i - 1] > 1) points.push({ x: x - 1, y: null })
      points.push({ x, y: values[i] ?? null })
    })
    return points
  }
  const positionOf = (batch: number) => {
    const i = batches.batch.findIndex(b => b >= batch)
    return positions[i === -1 ? positions.length - 1 : i]
  }
  const bands = batches.ranges.map(r => ({
    start: positionOf(r.start) - 0.5,
    end: positionOf(r.end) + 0.5,
    label: r.name,
  }))
  const batchLabel = (x: number) => {
    const nearest = positions.reduce((a, b) => (Math.abs(b - x) < Math.abs(a - x) ? b : a))
    return String(toBatch.get(nearest) ?? Math.round(x))
  }
  return (
    <div className="grid grid-cols-1 md:grid-cols-3 gap-2 max-w-6xl">
      <ReportChart
        title="Scale vs batch"
        points={series(batches.scale)}
        formatX={batchLabel}
        xLabel="Batch (sweeps end to end, alternate ones shaded)"
        yDecimals={3}
        bands={bands}
      />
      <ReportChart
        title="Rmerge vs batch"
        points={series(batches.rMerge)}
        formatX={batchLabel}
        xLabel="Batch"
        yDecimals={3}
        bands={bands}
      />
      <ReportChart
        title="<I/σ(I)> vs batch"
        points={series(batches.iOverSigma)}
        formatX={batchLabel}
        xLabel="Batch"
        yDecimals={1}
        bands={bands}
      />
    </div>
  )
}

function ShellTable({ shells }: { shells: MergingBin[] }) {
  return (
    <div className="overflow-auto rounded-lg border border-border max-w-4xl">
      <table className="text-xs tabular-nums border-collapse w-full">
        <thead className="bg-muted">
          <tr>
            {SHELL_COLUMNS.map(c => (
              <th key={c.key} className="px-2 py-1 text-right font-medium whitespace-nowrap">
                {c.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {shells.map((s, i) => (
            <tr key={i} className="even:bg-muted/40">
              {SHELL_COLUMNS.map(c => (
                <td key={c.key} className="px-2 py-0.5 text-right">
                  {fmt(s[c.key] as number | null, c.decimals)}
                  {c.key === 'ccHalf' && s.ccHalfSignificant ? '*' : ''}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="px-2 py-1 text-[11px] text-muted-foreground">
        * CC½ significant at the 0.1% level.
      </p>
    </div>
  )
}

// xia2.txt's spots-per-image histogram, as bars.
function SpotBars({ counts }: { counts: number[] }) {
  const peak = Math.max(...counts, 1)
  return (
    <svg
      viewBox={`0 0 ${counts.length * 4} 20`}
      className="h-5 w-24 text-[#257de0] dark:text-[#338ced]"
      preserveAspectRatio="none"
    >
      {counts.map((c, i) => (
        <rect key={i} x={i * 4} y={20 - (c / peak) * 20} width={3} height={(c / peak) * 20} fill="currentColor">
          <title>{`image ${i + 1}: ${c} spots`}</title>
        </rect>
      ))}
    </svg>
  )
}

function StatusString({ status }: { status: string }) {
  return (
    <span className="font-mono tracking-tight">
      {status.split('').map((ch, i) => (
        <span key={i} className={STATUS_CLASS[ch]} title={`image ${i + 1}: ${STATUS_LEGEND.find(([c]) => c === ch)?.[1] ?? ch}`}>
          {ch}
        </span>
      ))}
    </span>
  )
}

function outcomeClass(outcome: string) {
  if (outcome === 'scaled') return 'text-emerald-700 dark:text-emerald-400'
  if (outcome.startsWith('failed')) return 'text-red-700 dark:text-red-400'
  return 'text-amber-700 dark:text-amber-400'
}

function SweepTable({ sweeps }: { sweeps: ReportSweep[] }) {
  return (
    <div className="space-y-1">
      <div className="overflow-auto rounded-lg border border-border">
        <table className="text-xs tabular-nums border-collapse">
          <thead className="bg-muted">
            <tr>
              {['sweep', 'outcome', 'images', 'spots', 'per image', 'indexed', 'lattice', 'cell',
                'batches', 'rmsd (px)', 'integration status per image', 'mosaicity', 'notes'].map(h => (
                <th key={h} className="px-2 py-1 text-left font-medium whitespace-nowrap">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sweeps.map((s, i) => (
              <tr key={s.name + i} className="even:bg-muted/40 align-top">
                <td className="px-2 py-1 whitespace-nowrap font-mono" title={s.dataLocation}>
                  {s.name}
                </td>
                <td className={`px-2 py-1 whitespace-nowrap ${outcomeClass(s.outcome)}`}>{s.outcome}</td>
                <td className="px-2 py-1 whitespace-nowrap">
                  {s.imageRange ? `${s.imageRange[0]}–${s.imageRange[1]}` : '—'}
                </td>
                <td className="px-2 py-1 text-right">{s.spots?.total ?? '—'}</td>
                <td className="px-2 py-1">{s.spots ? <SpotBars counts={s.spots.perImage} /> : '—'}</td>
                <td className="px-2 py-1 whitespace-nowrap text-right">
                  {s.indexing?.nIndexed !== undefined
                    ? s.indexing.nSpots
                      ? `${s.indexing.nIndexed}/${s.indexing.nSpots}`
                      : s.indexing.nIndexed
                    : '—'}
                </td>
                <td
                  className="px-2 py-1"
                  title={
                    s.indexing?.finalSetting
                      ? 'In the setting the data were scaled in.'
                      : 'As indexed (P1); the sweep was not scaled.'
                  }
                >
                  {s.indexing?.lattice ?? '—'}
                </td>
                <td className="px-2 py-1 whitespace-nowrap font-mono">
                  {s.indexing ? s.indexing.cell.map(v => v.toFixed(2)).join(' ') : '—'}
                </td>
                <td className="px-2 py-1 whitespace-nowrap">
                  {s.batches ? `${s.batches[0]}–${s.batches[1]}` : '—'}
                </td>
                <td className="px-2 py-1 whitespace-nowrap">
                  {s.integration?.rmsdLow != null && s.integration.rmsdHigh != null
                    ? `${s.integration.rmsdLow.toFixed(2)}–${s.integration.rmsdHigh.toFixed(2)}`
                    : '—'}
                </td>
                <td className="px-2 py-1 whitespace-nowrap">
                  {s.integration ? <StatusString status={s.integration.status} /> : '—'}
                </td>
                <td className="px-2 py-1 text-right">{fmt(s.integration?.mosaicity, 3)}</td>
                <td className="px-2 py-1 text-muted-foreground min-w-[28rem]">
                  {s.notes.length ? s.notes.map((n, j) => <div key={j}>{n}</div>) : ''}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-[11px] text-muted-foreground font-mono">
        {STATUS_LEGEND.map(([ch, label]) => (
          <span key={ch} className="mr-3">
            <span className={STATUS_CLASS[ch]}>"{ch}"</span> =&gt; {label}
          </span>
        ))}
      </p>
    </div>
  )
}

// Sequential blue ramp, light -> dark (the dataviz reference palette's steps
// 100..700): t = 0 is the lightest, 1 the darkest.
const CC_RAMP = ['#cce3fd', '#9dc8f7', '#6aabf1', '#338ced', '#2370cd', '#1757ac', '#0e3d7e']

function ccColour(f: number): string {
  const t = Math.max(0, Math.min(1, f)) * (CC_RAMP.length - 1)
  const i = Math.min(CC_RAMP.length - 2, Math.floor(t))
  const mix = (a: string, b: string, f: number) => {
    const ch = (h: string, k: number) => parseInt(h.slice(1 + 2 * k, 3 + 2 * k), 16)
    const c = [0, 1, 2].map(k => Math.round(ch(a, k) + (ch(b, k) - ch(a, k)) * f))
    return `rgb(${c.join(',')})`
  }
  return mix(CC_RAMP[i], CC_RAMP[i + 1], t - i)
}

function ClusterView({ clusters }: { clusters: SweepClusters }) {
  const [hover, setHover] = useState<[number, number] | null>(null)
  const n = clusters.names.length
  const m = clusters.cc_matrix
  if (!n || m.length !== n) return <p className="text-xs text-muted-foreground">No CC matrix.</p>
  // Members of each cluster together, outliers last, so blocks read as squares.
  const order: number[] = []
  for (const c of clusters.clusters) for (const p of c.positions) if (!order.includes(p)) order.push(p)
  for (let p = 0; p < n; p++) if (!order.includes(p)) order.push(p)
  const clusterOf = new Map<number, number>()
  clusters.clusters.forEach((c, k) => c.positions.forEach(p => clusterOf.set(p, k + 1)))
  // The colour scale runs from the lowest off-diagonal CC (floored at 0) to 1:
  // sweeps of one crystal often all correlate above 0.8, and a fixed 0..1
  // scale would paint them one colour.
  let lo = 1
  for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) if (i !== j) lo = Math.min(lo, m[i][j])
  lo = Math.max(0, Math.min(lo, 0.99))
  const scaled = (cc: number) => (cc - lo) / (1 - lo)
  const cell = Math.max(8, Math.min(22, Math.floor(360 / n)))
  const size = cell * n
  const hovered = hover ? `${clusters.names[hover[0]]} × ${clusters.names[hover[1]]}: CC ${m[hover[0]][hover[1]].toFixed(3)}` : ''
  return (
    <div className="flex flex-wrap gap-6 items-start text-xs">
      <div className="space-y-1">
        <svg width={size} height={size} onMouseLeave={() => setHover(null)} role="img"
          aria-label="Pairwise intensity correlation between sweeps">
          {order.map((i, r) =>
            order.map((j, c) => (
              <rect key={`${i}-${j}`} x={c * cell} y={r * cell} width={cell - 1} height={cell - 1}
                fill={ccColour(scaled(m[i][j]))}
                stroke={hover && hover[0] === i && hover[1] === j ? 'currentColor' : 'none'}
                onMouseEnter={() => setHover([i, j])} />
            ))
          )}
        </svg>
        <div className="flex items-center gap-2 text-muted-foreground">
          <span>CC {lo > 0 ? lo.toFixed(2) : '≤ 0'}</span>
          <span className="inline-block h-2 w-24 rounded-sm"
            style={{ background: `linear-gradient(to right, ${CC_RAMP.join(',')})` }} />
          <span>1</span>
        </div>
        <p className="h-4 text-foreground tabular-nums">{hovered}</p>
      </div>
      <div className="space-y-1">
        {!clusters.found && <p className="text-muted-foreground">No OPTICS clustering reported.</p>}
        {clusters.clusters.map((c, k) => (
          <p key={k}>
            <span className="font-medium">Cluster {k + 1}</span>: {c.positions.length} sweeps,
            completeness {c.completeness.toFixed(1)}%, multiplicity {c.multiplicity.toFixed(1)}
          </p>
        ))}
        {clusters.found && (
          <p>
            <span className="font-medium">Outliers</span>: {clusters.outliers.length || 'none'}
          </p>
        )}
        <table className="border-collapse mt-1">
          <tbody>
            {order.map(p => (
              <tr key={p} className="even:bg-muted/40">
                <td className="pr-3 py-0.5 font-mono">{clusters.names[p]}</td>
                <td className="py-0.5 text-muted-foreground">
                  {clusterOf.has(p) ? `cluster ${clusterOf.get(p)}` : clusters.found ? 'outlier' : ''}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function ReportView({ report, defaultOpen }: { report: ProcessingReport; defaultOpen: boolean }) {
  const shells = report.merging?.shells ?? []
  return (
    <Section title={`Processing report: ${report.title}`} defaultOpen={defaultOpen}>
      <p className="text-xs text-muted-foreground">
        {report.nScaled} of {report.sweeps.length} sweep{report.sweeps.length === 1 ? '' : 's'} scaled
      </p>
      {report.notes.length > 0 && (
        <div className="text-xs text-muted-foreground font-mono space-y-0.5">
          {report.notes.map((n, i) => (
            <p key={i}>{n}</p>
          ))}
        </div>
      )}
      {report.statsNote && <p className="text-xs text-muted-foreground">{report.statsNote}</p>}
      <div className="flex flex-wrap gap-6 items-start">
        <Table1 heading={`For ${report.title}`} merging={report.merging} />
        <Symmetry report={report} />
      </div>
      {report.wavelengths && report.wavelengths.length > 0 && (
        <Section title={`By wavelength (${report.wavelengths.length})`}>
          <div className="flex flex-wrap gap-6 items-start">
            {report.wavelengths.map(w => {
              const heading = `λ = ${w.wavelength.toFixed(5)} Å (${w.nSweeps} sweep${w.nSweeps === 1 ? '' : 's'})`
              return w.merging ? (
                <Table1 key={w.wavelength} heading={heading} merging={w.merging} />
              ) : (
                <p key={w.wavelength} className="text-xs text-muted-foreground">
                  {heading}: {w.statsNote}
                </p>
              )
            })}
          </div>
        </Section>
      )}
      {report.wavelengthNote && <p className="text-xs text-muted-foreground">{report.wavelengthNote}</p>}
      {report.clusters && (
        <Section title="Sweep clustering (dials.correlation_matrix)">
          <ClusterView clusters={report.clusters} />
        </Section>
      )}
      {shells.length > 1 && (
        <Section title="Analysis by resolution">
          <ResolutionPlots shells={shells} />
        </Section>
      )}
      {report.batches && report.batches.batch.length > 1 && (
        <Section title="Analysis by batch">
          <BatchPlots batches={report.batches} />
        </Section>
      )}
      {report.batchNote && <p className="text-xs text-muted-foreground">{report.batchNote}</p>}
      {shells.length > 0 && (
        <Section title={`Statistics by resolution shell (${report.merging?.nBins ?? shells.length} bins)`} defaultOpen={false}>
          <ShellTable shells={shells} />
        </Section>
      )}
      <Section title="Sweeps">
        <SweepTable sweeps={report.sweeps} />
      </Section>
      {report.files.length > 0 && (
        <Section title="Output files" defaultOpen={false}>
          <table className="text-xs border-collapse">
            <tbody>
              {report.files.map(f => (
                <tr key={f.path}>
                  <td className="pr-3 py-0.5 whitespace-nowrap text-muted-foreground">{f.label}</td>
                  <td className="py-0.5 font-mono break-all">{f.path}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Section>
      )}
    </Section>
  )
}

export function ProcessingReports({
  reports,
  reportPath,
}: {
  reports: ProcessingReport[]
  reportPath?: string | null
}) {
  if (reports.length === 0) return null
  return (
    <div className="space-y-4 pt-2 border-t border-border">
      {reportPath && (
        <p className="text-xs text-muted-foreground">
          Text report (xia2.txt layout) saved to <span className="font-mono">{reportPath}</span>
        </p>
      )}
      {reports.map((r, i) => (
        <ReportView key={r.title + i} report={r} defaultOpen={reports.length === 1} />
      ))}
    </div>
  )
}
