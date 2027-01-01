import { useEffect, useRef, useState } from 'react'
import { FolderOpen, Table } from 'lucide-react'
import { ProgressTabTrigger } from '@/components/ui/ProgressTabTrigger'
import { TabLoadingIndicator } from '@/components/ui/TabLoadingIndicator'
import { ClipLoader } from 'react-spinners'
import { usePipelineContext, type PipelineSummary, type PipelineSummaryRow } from '@/contexts/pipeline/PipelineContext'
import { useRootContext } from '@/contexts/RootContext'
import { useImportContext } from '@/contexts/ImportContext'
import { serverMessage } from '@/lib/protocol'
import { ProcessingReports, SpotBars } from './ProcessingReport'
import type { ProcessingReportData, ReportSweep } from './reportTypes'

type Format = 'int' | 'text' | 'path' | 'sweep' | number

// Keys and headers match pipeline/pipeline_summary.py's COLUMNS; a number is
// the decimal places shown.
const COLUMNS: { key: string; header: string; format: Format }[] = [
  { key: 'imageset', header: 'imageset', format: 'int' },
  { key: 'dMin', header: 'high res limit', format: 2 },
  { key: 'dMax', header: 'low res limit', format: 2 },
  { key: 'completeness', header: 'completeness', format: 1 },
  { key: 'rMerge', header: 'Rmerge', format: 3 },
  { key: 'rMeas', header: 'Rmeas', format: 3 },
  { key: 'rPim', header: 'Rpim', format: 3 },
  { key: 'ccHalf', header: 'CC1/2', format: 3 },
  { key: 'iOverSigma', header: 'I/sigma', format: 2 },
  { key: 'a', header: 'a', format: 3 },
  { key: 'aErr', header: 'a error', format: 4 },
  { key: 'b', header: 'b', format: 3 },
  { key: 'bErr', header: 'b error', format: 4 },
  { key: 'c', header: 'c', format: 3 },
  { key: 'cErr', header: 'c error', format: 4 },
  { key: 'alpha', header: 'alpha', format: 3 },
  { key: 'alphaErr', header: 'alpha error', format: 4 },
  { key: 'beta', header: 'beta', format: 3 },
  { key: 'betaErr', header: 'beta error', format: 4 },
  { key: 'gamma', header: 'gamma', format: 3 },
  { key: 'gammaErr', header: 'gamma error', format: 4 },
  { key: 'cellVolume', header: 'cell volume', format: 1 },
  { key: 'spaceGroup', header: 'space group', format: 'text' },
  { key: 'numIndexed', header: 'num spots indexed', format: 'int' },
  { key: 'numUnindexed', header: 'num spots unindexed', format: 'int' },
  { key: 'pctIndexed', header: '% spots indexed', format: 1 },
  { key: 'dataLocation', header: 'data location', format: 'path' },
  { key: 'outputLocation', header: 'output location', format: 'path' },
]

const HEADER_TITLES: Record<string, string> = {
  dMin: 'Å',
  dMax: 'Å',
  completeness: '%',
  rMerge:
    'Needs symmetry-equivalent reflections within this dataset; "—" when it has none ' +
    '(common for small wedges).',
  rMeas: 'See Rmerge.',
  rPim: 'See Rmerge.',
  ccHalf: 'See Rmerge.',
  cellVolume: 'Å³',
}

// From the processing report's sweep (matched by data location), after the
// column named; not in pipeline_summary.py's COLUMNS or the CSV
const SWEEP_COLUMNS: { key: string; header: string; after: string }[] = [
  { key: 'sweepOutcome', header: 'outcome', after: 'imageset' },
  { key: 'sweepImages', header: 'images', after: 'imageset' },
  { key: 'sweepPerImage', header: 'per image', after: 'numUnindexed' },
  { key: 'sweepLattice', header: 'lattice', after: 'spaceGroup' },
  { key: 'sweepRmsd', header: 'rmsd (px)', after: 'pctIndexed' },
  { key: 'sweepMosaicity', header: 'mosaicity', after: 'pctIndexed' },
]

type Column = { key: string; header: string; format: Format }

function withSweepColumns(columns: Column[]): Column[] {
  return columns.flatMap((c): Column[] => [
    c,
    ...SWEEP_COLUMNS.filter(s => s.after === c.key).map((s): Column => ({ key: s.key, header: s.header, format: 'sweep' })),
  ])
}

function outcomeClass(outcome: string) {
  if (outcome === 'scaled') return 'text-emerald-700 dark:text-emerald-400'
  if (outcome.startsWith('failed')) return 'text-red-700 dark:text-red-400'
  return 'text-amber-700 dark:text-amber-400'
}

function SweepCell({ sweep, column }: { sweep: ReportSweep | undefined; column: Column }) {
  const none = <span className="text-muted-foreground">—</span>
  if (!sweep) return none
  switch (column.key) {
    case 'sweepOutcome':
      return <span className={outcomeClass(sweep.outcome)}>{sweep.outcome}</span>
    case 'sweepImages':
      return sweep.imageRange ? <>{`${sweep.imageRange[0]}–${sweep.imageRange[1]}`}</> : none
    case 'sweepPerImage':
      return sweep.spots ? <SpotBars counts={sweep.spots.perImage} /> : none
    case 'sweepLattice':
      return sweep.indexing ? (
        <span
          title={sweep.indexing.finalSetting ? 'In the setting the data were scaled in.' : 'As indexed (P1); the sweep was not scaled.'}
        >
          {sweep.indexing.lattice}
        </span>
      ) : none
    case 'sweepRmsd':
      return sweep.integration?.rmsdLow != null && sweep.integration.rmsdHigh != null
        ? <>{`${sweep.integration.rmsdLow.toFixed(2)}–${sweep.integration.rmsdHigh.toFixed(2)}`}</>
        : none
    case 'sweepMosaicity':
      return sweep.integration?.mosaicity != null ? <>{sweep.integration.mosaicity.toFixed(3)}</> : none
    default:
      return none
  }
}

// Each row's sweep: same data location (a dataset's, or a sweep's first image)
function matchSweeps(rows: PipelineSummaryRow[], reports: ProcessingReportData[]) {
  const unused = reports.flatMap(r => r.sweeps)
  return rows.map(row => {
    const i = unused.findIndex(s => s.dataLocation === row.dataLocation)
    return i < 0 ? undefined : unused.splice(i, 1)[0]
  })
}

// The cell's errors, shown only when the run was given a unit cell
const ERROR_KEYS = new Set(['aErr', 'bErr', 'cErr', 'alphaErr', 'betaErr', 'gammaErr'])

const isNumeric = (format: Format) => typeof format === 'number' || format === 'int'

function Cell({ row, column }: { row: PipelineSummaryRow; column: Column }) {
  const value = row[column.key]
  if (value === null || value === undefined || value === '') {
    return <span className="text-muted-foreground">—</span>
  }
  switch (column.format) {
    case 'int':
      return <>{Math.round(Number(value))}</>
    case 'text':
      return <>{String(value)}</>
    case 'path':
      return (
        <span className="block max-w-64 truncate font-mono" title={String(value)}>
          {String(value)}
        </span>
      )
    case 'sweep':
      return <span className="text-muted-foreground">—</span>
    default:
      return <>{Number(value).toFixed(column.format)}</>
  }
}

// Cell columns are per-sweep crystal models; the combined row has none.
const CELL_KEYS = new Set(['a', 'aErr', 'b', 'bErr', 'c', 'cErr', 'alpha', 'alphaErr', 'beta',
  'betaErr', 'gamma', 'gammaErr', 'cellVolume'])

// One per input folder (each folder's datasets are scaled together). A lone
// combined row stays pinned to the bottom of the table; several can't all
// pin to the same spot, so they flow after the dataset rows instead.
// Its label spans the imageset column
const LABEL_SPAN = 1

function CombinedRow({ row, sticky, columns }: { row: PipelineSummaryRow; sticky: boolean; columns: Column[] }) {
  const groupName = row.groupName ? String(row.groupName) : null
  return (
    <tr
      className={`${sticky ? 'sticky bottom-0 ' : ''}bg-card font-medium`}
      title={
        groupName
          ? `Merging statistics over every dataset in ${groupName}, from one dials.scale run on them together.`
          : 'Merging statistics over every dataset, from the one dials.scale run on all of them together.'
      }
    >
      <td colSpan={LABEL_SPAN} className="px-2 py-1.5 whitespace-nowrap border-t-2 border-border">
        {groupName ? `All in ${groupName} (scaled together)` : 'All (scaled together)'}
      </td>
      {columns.slice(LABEL_SPAN).map(column => (
        <td
          key={column.key}
          className={`px-2 py-1.5 whitespace-nowrap border-t-2 border-border ${
            isNumeric(column.format) ? 'text-right' : ''
          }`}
        >
          {CELL_KEYS.has(column.key) || column.format === 'sweep' ? (
            <span className="text-muted-foreground" title="Each dataset keeps its own cell.">
              —
            </span>
          ) : (
            <Cell row={row} column={column} />
          )}
        </td>
      ))}
    </tr>
  )
}

interface RowMenu {
  x: number
  y: number
  row: PipelineSummaryRow
}

// Flashes when the table changes (the server resends it unchanged too)
function useReportUpdates(summary: PipelineSummary | null) {
  const content = summary?.rows?.length
    ? JSON.stringify([summary.rows, summary.combinedGroups, summary.reports])
    : null
  const last = useRef<string | null>(null)
  const [flash, setFlash] = useState(0)
  useEffect(() => {
    if (content && content !== last.current) setFlash(n => n + 1)
    last.current = content
  }, [content])
  return flash
}

export function PipelineOutputTrigger() {
  const { summary, summaryLoading } = usePipelineContext()
  const flash = useReportUpdates(summary)
  return (
    <ProgressTabTrigger value="pipeline_output" progress={0} flash={flash} loading={summaryLoading} className={summaryLoading ? "border border-foreground flex-1" : "flex-1"} disabled={!summary?.rows?.length && !summaryLoading} data-testid="pipeline-output-tab">
      {summaryLoading
        ? <span className="mr-1.5 inline-flex"><TabLoadingIndicator loading /></span>
        : <Table className="size-4 mr-1.5" />}
      Pipeline Report
    </ProgressTabTrigger>
  )
}

export function PipelineOutputPanel() {
  const { summary, summaryLoading } = usePipelineContext()
  const { serverWS, setActiveAlgorithmTab, setAlgorithmView } = useRootContext()
  const { setBrowseImagesEnabled, softwareBackend } = useImportContext()
  const rows = summary?.rows ?? []
  const combinedGroups = summary?.combinedGroups ?? (summary?.combined ? [summary.combined] : [])
  const remoteHost = summary?.host && summary.host !== 'local' ? summary.host : null
  const reports = (summary?.reports ?? []) as ProcessingReportData[]
  const columns = withSweepColumns(summary?.unitCellGiven ? COLUMNS : COLUMNS.filter(c => !ERROR_KEYS.has(c.key)))
  const sweeps = matchSweeps(rows, reports)

  const openInDiffraView = (folder: string) => {
    setBrowseImagesEnabled(false)
    setActiveAlgorithmTab('import')
    setAlgorithmView('details')
    serverWS.current?.send(
      serverMessage('file.open_processing_folder', { paths: [folder], backend: softwareBackend, args: {} })
    )
  }

  const [menu, setMenu] = useState<RowMenu | null>(null)

  useEffect(() => {
    if (!menu) return
    const close = () => setMenu(null)
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && close()
    window.addEventListener('mousedown', close)
    window.addEventListener('keydown', onKey)
    window.addEventListener('blur', close)
    return () => {
      window.removeEventListener('mousedown', close)
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('blur', close)
    }
  }, [menu])

  const menuFolder = menu ? String(menu.row.outputLocation ?? '') : ''
  const openDisabledReason = remoteHost
    ? `This run's folders are on ${remoteHost}, not this machine.`
    : !menuFolder
      ? 'No output folder for this dataset.'
      : null

  return (
    // The whole tab scrolls once a report is under the table; the table keeps
    // its own scroll (and sticky header/combined row) inside a capped height.
    <div className={`dark w-full h-full flex flex-col text-base p-3 gap-2 min-h-0 overflow-auto rounded-lg border ${summaryLoading ? "border-foreground" : "border-border"} bg-card text-card-foreground`} data-testid="pipeline-output">
      {summaryLoading && (
        <div
          className={`${rows.length === 0 ? 'flex-1 ' : 'shrink-0 '}flex items-center justify-center gap-2 text-muted-foreground`}
          data-testid="pipeline-output-loading"
        >
          <ClipLoader color="#ffffff" size={16} aria-label="Loading Spinner" />
          Loading pipeline report…
        </div>
      )}
      {rows.length === 0 ? null : (
        <>
          {summary?.csvPath && (
            <p className="shrink-0 text-base text-muted-foreground font-mono truncate" title={summary.csvPath}>
              {summary.csvPath}
            </p>
          )}
          <div
            className={`${
              reports.length > 0 ? 'max-h-[60vh] shrink-0' : 'flex-1 min-h-0'
            } overflow-auto rounded-lg border border-border`}
            onScroll={() => setMenu(null)}
          >
            <table className="text-base tabular-nums border-collapse">
              <thead className="sticky top-0 z-10 bg-muted">
                <tr>
                  {columns.map(column => (
                    <th
                      key={column.key}
                      title={HEADER_TITLES[column.key]}
                      className={`px-2 py-1.5 font-medium whitespace-nowrap border-b border-border ${
                        isNumeric(column.format) ? 'text-right' : 'text-left'
                      }`}
                    >
                      {column.header}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((row, index) => (
                  <tr
                    key={`${row.dataset ?? index}:${row.imageset ?? 0}`}
                    title={row.dataset ? String(row.dataset) : undefined}
                    data-testid="output-row"
                    className={`even:bg-muted/40 hover:bg-accent/60 ${
                      menu?.row === row ? 'bg-accent/60' : ''
                    }`}
                    onContextMenu={e => {
                      e.preventDefault()
                      setMenu({ x: e.clientX, y: e.clientY, row })
                    }}
                  >
                    {columns.map(column => (
                      <td
                        key={column.key}
                        className={`px-2 py-1 whitespace-nowrap border-b border-border/60 ${
                          isNumeric(column.format) ? 'text-right' : ''
                        }`}
                      >
                        {column.format === 'sweep'
                          ? <SweepCell sweep={sweeps[index]} column={column} />
                          : <Cell row={row} column={column} />}
                      </td>
                    ))}
                  </tr>
                ))}
                {combinedGroups.map((row, i) => (
                  <CombinedRow
                    key={String(row.group ?? i)}
                    row={row}
                    sticky={combinedGroups.length === 1}
                    columns={columns}
                  />
                ))}
              </tbody>
            </table>
          </div>
          {menu && (
            <div
              className="fixed z-50 min-w-52 rounded-md border border-border bg-card shadow-xl py-1 text-sm"
              // Kept inside the window near its right/bottom edge
              style={{
                left: Math.min(menu.x, window.innerWidth - 300),
                top: Math.min(menu.y, window.innerHeight - 110),
              }}
              onMouseDown={e => e.stopPropagation()}
            >
              <div className="px-3 py-1.5 font-semibold text-muted-foreground border-b border-border mb-1 truncate max-w-72">
                {String(menu.row.dataset ?? 'Dataset')}
              </div>
              <button
                type="button"
                data-testid="open-dataset"
                disabled={openDisabledReason !== null}
                title={openDisabledReason ?? menuFolder}
                className="w-full flex items-center gap-2 px-3 py-1.5 text-left hover:bg-accent disabled:opacity-50 disabled:hover:bg-transparent"
                onClick={() => {
                  openInDiffraView(menuFolder)
                  setMenu(null)
                }}
              >
                <FolderOpen className="size-3.5" />
                Open dataset
              </button>
              {openDisabledReason && (
                <p className="px-3 pt-1 pb-1.5 text-muted-foreground max-w-72">{openDisabledReason}</p>
              )}
            </div>
          )}
          {combinedGroups
            .filter(row => row.statsNote)
            .map((row, i) => (
              <p key={String(row.group ?? i)} className="text-base text-muted-foreground">
                Scaled together{row.groupName ? ` (${String(row.groupName)})` : ''}:{' '}
                {String(row.statsNote)}
              </p>
            ))}
          <ProcessingReports reports={reports} reportPath={summary?.reportPath} />
        </>
      )}
    </div>
  )
}
